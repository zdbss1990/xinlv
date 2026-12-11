import asyncio
import concurrent.futures
import json
import sqlite3
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient

import accounts
import app
import profiles
from access import COOKIE, digest, session_actor

ORIGIN = {"Origin": "http://testserver", "X-Xinglv-Request": "1"}


def command():
    return {"Idempotency-Key": str(uuid.uuid4())}


class TestIdentity:
    """Deterministic identity-service fixture. It sends no email and never runs in the application."""
    name = "fixture"

    def __init__(self):
        self.lock = threading.Lock()
        self.registered = {}
        self.consumed = set()
        self.login_gate = None

    def register(self, email, password):
        with self.lock:
            self.registered.setdefault(email, password)

    def resend(self, email):
        pass

    def forgot(self, email):
        pass

    def verify(self, token, purpose):
        email = token.split(":", 1)[-1]
        with self.lock:
            if (purpose, token) in self.consumed or email not in self.registered:
                raise accounts.ProviderError("LINK_INVALID_OR_USED", 400)
            self.consumed.add((purpose, token))
        return accounts.Identity(self.name, email, email)

    def login(self, email, password):
        if self.registered.get(email) != password:
            raise accounts.ProviderError("INVALID_CREDENTIALS", 401)
        if self.login_gate:
            accepted, release = self.login_gate
            accepted.set()
            if not release.wait(5):
                raise RuntimeError("test synchronization timeout")
        return accounts.Identity(self.name, email, email)

    def reset(self, identity, password):
        self.registered[identity.email] = password


class AccountTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app, "DATABASE", str(Path(directory) / "accounts.sqlite3")))
        self.identity = TestIdentity()
        self.enterContext(patch("accounts.identity_provider", return_value=self.identity))
        self.client = self.enterContext(TestClient(app.app, headers=ORIGIN))
        self.b = self.enterContext(TestClient(app.app, headers=ORIGIN))

    def verified_client(self, client, letter):
        email = f"{letter}@example.test"
        self.assertEqual(client.post("/api/auth/register", json={"email": email, "password": "example-password"}).status_code, 202)
        result = client.post("/api/auth/email/verify", json={"verification_token": "email:"+email})
        self.assertEqual(result.status_code, 200, result.text)
        client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
        return result.json()["user"]["id"]

    def test_vertical_uploaded_pdf_isolation_and_logout(self):
        """AUTH-01 OWN-01: A uploads/previews, B denied, A's old session stops."""
        self.assertEqual(self.client.get("/api/resumes").status_code, 401, "Step 1 expected anonymous private API to return 401")
        owner = self.verified_client(self.client, "owner")
        self.verified_client(self.b, "other")
        with fitz.open() as pdf:
            pdf.new_page().insert_text((50, 50), "Private resume content")
            original = pdf.tobytes()
        response = self.client.post("/api/uploads?session_id=owner-chat", files={"file": ("resume.pdf", original)}, headers=command())
        self.assertEqual(response.status_code, 200, f"Step 2 expected upload accepted, got {response.text}")
        resource_id = response.json()["id"]
        src = f"/api/uploads/{resource_id}"
        self.assertEqual(self.client.get(src + "/pdf").content, original, "Step 3 expected owner preview bytes")
        resume = self.client.put("/api/resumes/owner-resume", json={"title": "Owner", "body": "Private"}, headers=command())
        self.assertEqual(resume.status_code, 200, resume.text)
        self.assertEqual(self.b.get("/api/resumes").json(), [])
        self.assertEqual(self.b.put("/api/resumes/owner-resume", json={"title": "Other", "body": "Other"}, headers=command()).status_code, 404)
        rewrite_id = uuid.uuid4().hex
        with app.db() as conn:
            conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,0)",
                         (rewrite_id, "owner-chat", uuid.uuid4().hex, "resume_section_rewrite", "succeeded", 1, "SUGGESTION_READY"))
            conn.execute("""INSERT INTO rewrite_runs(run_id,source_id,section_id,section_title,base_version,section_hash,instruction)
                VALUES(?,?,?,?,?,?,?)""", (rewrite_id, resource_id, "sec", "Section", 0, "fixture", "Improve"))
            conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)",
                         (rewrite_id, "owner-chat", rewrite_id, "assistant", "private result"))
            conn.execute("""INSERT INTO rewrite_suggestions(id,message_id,before_text,proposed,state)
                VALUES(?,?,?,?,?)""", (rewrite_id, rewrite_id, "private before", "private proposed", "pending"))
            self.assertEqual(conn.execute("SELECT owner_user_id FROM sessions WHERE id='owner-chat'").fetchone()[0], owner)
        self.assertEqual(self.client.get(f"/api/rewrite/owner-chat/runs/{rewrite_id}/diagnostics").status_code, 200)
        self.assertEqual(self.client.get(f"/api/rewrite/owner-chat/suggestions/{rewrite_id}").status_code, 200)
        print("OWN-PDF 1/5 Anonymous private list → 401")
        print("OWN-PDF 2/5 A verified and uploaded → 200")
        print("OWN-PDF 3/5 A PDF bytes match and own rewrite diagnostics → 200")
        for path in [src, src + "/pdf", src + "/draft", src + "/events", "/api/sessions/owner-chat/uploads",
                     "/api/chat/owner-chat/messages", f"/api/rewrite/owner-chat/sources/{resource_id}",
                     f"/api/rewrite/owner-chat/runs/{rewrite_id}/diagnostics",
                     f"/api/rewrite/owner-chat/runs/{rewrite_id}/events",
                     f"/api/rewrite/owner-chat/suggestions/{rewrite_id}",
                     "/api/chat/owner-chat/runs/inaccessible/events"]:
            with self.subTest(path=path):
                self.assertEqual(self.b.get(path).status_code, 404, "Step 4 expected non-owner denied")
        print("OWN-PDF 4/5 B cannot read A PDF, rewrite, diagnostics or SSE → 404")
        token = self.client.cookies.get(COOKIE)
        with app.db() as conn:
            actor = session_actor(conn, digest(token))
        async def existing_stream():
            iterator = app.events(resource_id, 0, actor).body_iterator
            self.assertIn("data:", await anext(iterator))
            self.assertEqual(self.client.post("/api/auth/logout").status_code, 204)
            # A frame already yielded from a batch may be in flight. The next read must stop.
            with self.assertRaises(StopAsyncIteration):
                for _ in range(4):
                    await asyncio.wait_for(anext(iterator), 2)
        asyncio.run(existing_stream())
        self.client.cookies.set(COOKIE, token)
        self.assertEqual(self.client.get(src + "/pdf").status_code, 401, "Step 5 expected old Cookie revoked")
        print("OWN-PDF 5/5 Logout stopped the existing SSE and old Cookie → 401")

    def test_parallel_signup_and_one_time_link(self):
        email = "parallel@example.test"
        with concurrent.futures.ThreadPoolExecutor() as pool:
            futures = [pool.submit(client.post, "/api/auth/register", json={"email": email, "password": "example-password"})
                       for client in (self.client, self.b)]
            statuses = sorted(f.result().status_code for f in futures)
            self.assertEqual(statuses, [202, 429])
            replies = [pool.submit(client.post, "/api/auth/email/verify", json={"verification_token": "email:"+email})
                       for client in (self.client, self.b)]
            self.assertEqual(sorted(f.result().status_code for f in replies), [200, 400])
        with app.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM users").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM user_identities").fetchone()[0], 1)

    def test_reset_invalidates_concurrent_old_login(self):
        self.verified_client(self.client, "reset")
        mail = "reset@example.test"
        self.identity.login_gate = threading.Event(), threading.Event()
        accepted, release = self.identity.login_gate
        with concurrent.futures.ThreadPoolExecutor() as pool:
            pending = pool.submit(self.b.post, "/api/auth/login", json={"email": mail, "password": "example-password"})
            try:
                self.assertTrue(accepted.wait(5))
                result = self.client.post("/api/auth/password/reset", json={"recovery_token": "reset:"+mail, "new_password": "new-example-password"})
                self.assertEqual(result.status_code, 204, result.text)
                self.assertEqual(self.client.post("/api/auth/password/reset", json={"recovery_token": "reset:"+mail, "new_password": "new-example-password"}).status_code, 400)
            finally:
                release.set()
            self.assertEqual(pending.result().status_code, 409)
        self.assertEqual(self.b.get("/api/auth/me").status_code, 401)

    def test_preferences_revision_replay_clear_and_false(self):
        user = self.verified_client(self.client, "prefs")
        key = "/api/me/profile-card/fields/interview.language"
        self.assertEqual(self.client.get("/api/me/profile-card").json()["fields"]["interview.language"]["state"], "unset")
        headers = command()
        body = {"expected_revision": 0, "value": "en"}
        saved = self.client.put(key, json=body, headers=headers)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.put(key, json=body, headers=headers).json(), saved.json())
        self.assertEqual(self.client.put(key, json={"expected_revision": 0, "value": "zh-CN"}, headers=command()).status_code, 409)
        self.assertEqual(self.client.put(key, json={"expected_revision": 0, "value": "zh-CN"}, headers=headers).status_code, 409)
        chat = self.client.post("/api/chat/pref-chat/messages?stream=true", json={"text": "以后面试默认用英文"}, headers=command()).json()
        self.assertEqual(chat["reason"], "PROFILE_UPDATED")
        cleared = self.client.delete(key + "?expected_revision=2", headers=command())
        self.assertEqual(cleared.status_code, 200, cleared.text)
        with app.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            stale = profiles.change_field(conn, user, "interview.language", "set", "en", "late-extractor", message_id=chat["run_id"])
            self.assertEqual(stale["status"], "stale")
        for field, value in [("jobs.commute_max_minutes", 0), ("jobs.accept_remote", False)]:
            self.assertEqual(self.client.put("/api/me/profile-card/fields/" + field, json={"expected_revision": 0, "value": value}, headers=command()).status_code, 200)
        result = self.client.get("/api/me/profile-card").json()["fields"]
        self.assertEqual(result["interview.language"]["state"], "cleared")
        self.assertEqual(result["interview.language"]["effective_value"], "zh-CN")
        self.assertIs(result["jobs.accept_remote"]["value"], False)
        self.assertEqual(result["jobs.commute_max_minutes"]["value"], 0)

    def test_new_context_one_batch_and_explicit_language(self):
        self.verified_client(self.client, "context")
        self.assertEqual(self.client.put("/api/me/profile-card/fields/career.primary_role", json={"expected_revision": 0, "value": "前端全栈"}, headers=command()).status_code, 200)
        upload = self.client.post("/api/uploads?session_id=new", files={"file": ("resume.txt", b"New resume content")}, headers=command()).json()
        with patch("profiles.read_fields", wraps=profiles.read_fields) as read:
            result = self.client.post("/api/chat/new/messages?stream=true", headers=command(),
                                      json={"text": "根据刚上传的简历，做7天面试计划，这次用英文", "attachment": upload["id"]}).json()
            read.assert_called_once()
            self.assertEqual(read.call_args.args[-1], ["career.primary_role"])
        with app.db() as conn:
            refs = json.loads(conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='chat_input'", (result["run_id"],)).fetchone()[0])
        self.assertNotIn("history", refs)
        self.assertEqual(refs["task_context"]["parameters"], {"language": "en", "days": 7, "target_role": "前端全栈"})
        self.assertIsNone(refs["task_context"]["resources"]["job_description"])
        self.assertEqual(refs["task_context"]["resources"]["resume"]["id"], upload["id"])


class MigrationTest(unittest.TestCase):
    def test_v7_copy_and_restore(self):
        root = Path(app.__file__).parent
        with tempfile.TemporaryDirectory() as temp:
            original, upgraded = (Path(temp) / name for name in ("v7.sqlite3", "v8.sqlite3"))
            with sqlite3.connect(original) as conn:
                for n in range(1, 8):
                    conn.executescript((root / f"{n:03}.sql").read_text())
                conn.execute("INSERT INTO sessions VALUES('old-session',1)")
                conn.execute("INSERT INTO resume_library(id,active_version) VALUES('old-resume',1)")
                conn.execute("INSERT INTO resume_versions VALUES('old-resume',1,'Old title','Old body',1)")
            with sqlite3.connect(original) as old, sqlite3.connect(upgraded) as copy:
                old.backup(copy)
                copy.executescript((root / "008.sql").read_text())
                self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], 8)
                self.assertIsNone(copy.execute("SELECT owner_user_id FROM sessions").fetchone()[0])
                self.assertIsNone(copy.execute("SELECT owner_user_id FROM resume_library").fetchone()[0])
                self.assertEqual(copy.execute("SELECT body FROM resume_versions").fetchone()[0], "Old body")
                self.assertEqual(copy.execute("PRAGMA foreign_key_check").fetchall(), [])
                old.backup(copy)
                self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], 7)
                self.assertEqual(copy.execute("SELECT body FROM resume_versions").fetchone()[0], "Old body")
