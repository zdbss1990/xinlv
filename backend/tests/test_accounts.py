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


class AccountTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app, "DATABASE", str(Path(directory) / "accounts.sqlite3")))
        self.client = self.enterContext(TestClient(app.app, headers=ORIGIN))
        self.b = self.enterContext(TestClient(app.app, headers=ORIGIN))

    def registered_client(self, client, username):
        result = client.post("/api/auth/register", json={"username": username, "password": "example-password"})
        self.assertEqual(result.status_code, 201, result.text)
        client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
        return result.json()["user"]["id"]

    def test_map_suggestions_disabled_and_authenticated(self):
        endpoint = "/api/maps/suggestions?query=西二旗&city=北京"
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.registered_client(self.client, "map-user")
        with patch.dict("os.environ", {"XINGLV_MAP_ENABLED": "0", "XINGLV_BAIDU_MAP_AK": "not-live"}), patch("map_places.httpx.Client") as provider:
            result = self.client.get(endpoint)
            self.assertEqual(result.json(), {"available": False, "items": []})
            provider.assert_not_called()

    def test_map_reverse_diagnostics_and_safe_provider_error(self):
        endpoint = "/api/maps/reverse?lat=39.9&lng=116.4"
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.registered_client(self.client, "map-reverse-user")
        with patch.dict("os.environ", {"XINGLV_MAP_ENABLED": "0"}):
            self.assertEqual(self.client.get(endpoint).json()["detail"], "MAP_NOT_CONFIGURED")
        with patch.dict("os.environ", {"XINGLV_MAP_ENABLED": "1", "XINGLV_BAIDU_MAP_AK": "test-only-ak"}), patch("map_places.httpx.Client") as provider, patch("map_places._count", 0), patch("map_places._last", 0):
            response = provider.return_value.__enter__.return_value.get.return_value
            response.json.return_value = {"status": 240, "message": "test-only-ak must not appear"}
            failed = self.client.get(endpoint)
            self.assertEqual(failed.status_code, 503)
            self.assertEqual(failed.json(), {"detail":"MAP_BAIDU_240"})
            self.assertNotIn("test-only-ak", failed.text)
            response.json.return_value = {"status": 210}
            self.assertEqual(self.client.get(endpoint).json()["detail"], "MAP_BAIDU_210")
            response.json.return_value = {"status": 0, "result": {"formatted_address": "测试地点"}}
            self.assertEqual(self.client.get(endpoint).json(), {"address":"测试地点"})
            params = provider.return_value.__enter__.return_value.get.call_args.kwargs["params"]
            self.assertEqual(params["location"], "39.9,116.4")
            self.assertEqual(params["coordtype"], "bd09ll")

    def test_vertical_uploaded_pdf_isolation_and_logout(self):
        """AUTH-01 OWN-01: A uploads/previews, B denied, A's old session stops."""
        self.assertEqual(self.client.get("/api/resumes").status_code, 401, "Step 1 expected anonymous private API to return 401")
        owner = self.registered_client(self.client, "owner")
        self.registered_client(self.b, "other")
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
        print("OWN-PDF 2/5 A registered and uploaded → 200")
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

    def test_workspace_library_attachment_uses_owner_and_explicit_selection(self):
        self.registered_client(self.client, "library-owner")
        self.registered_client(self.b, "library-other")
        response = self.client.post("/api/uploads?session_id=original-chat",
                                    files={"file": ("private.txt", b"Private resume evidence")}, headers=command())
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()["id"]
        url = "/api/chat/new-chat/messages?stream=true"
        sent = self.client.post(url, json={"text": "预览这份简历", "attachment": source}, headers=command())
        self.assertEqual(sent.json()["reason"], "PREVIEW_AVAILABLE", sent.text)
        self.assertEqual(sent.json()["attachment"], source)
        history = self.client.get("/api/chat/new-chat/messages").json()
        self.assertEqual(history[0]["file_name"], "private.txt")
        self.assertTrue(history[0]["file_available"])
        unbound = self.client.post(url, json={"text": "预览这份简历"}, headers=command())
        self.assertEqual(unbound.json()["reason"], "ATTACHMENT_REQUIRED", unbound.text)
        blocked = self.b.post("/api/chat/other-chat/messages?stream=true",
                              json={"text": "预览这份简历", "attachment": source}, headers=command())
        self.assertEqual(blocked.json()["reason"], "ATTACHMENT_UNAVAILABLE", blocked.text)
        self.assertFalse(self.b.get("/api/chat/other-chat/messages").json()[0]["file_name"])

    def test_workspace_preflight_before_scoring(self):
        self.registered_client(self.client, "gate-owner")
        self.registered_client(self.b, "gate-other")
        upload = self.client.post("/api/uploads?session_id=gate-session",
                                  files={"file": ("private.txt", b"private")}, headers=command()).json()
        body = {"tag_id": "resume_optimize", "text": "优化简历"}
        with patch("chat_runtime.score_route") as scorer:
            denied = self.b.post("/api/chat/gate-session/messages?stream=true", json=body, headers=command())
            self.assertEqual(denied.status_code, 404)
            blocked = self.b.post("/api/chat/gate-other-session/messages?stream=true",
                                  json={**body, "attachment": upload["id"]}, headers=command())
            self.assertEqual(blocked.json()["reason"], "ATTACHMENT_UNAVAILABLE")
            bad_version = self.client.post("/api/chat/gate-session/messages?stream=true",
                                          json={**body, "attachment": upload["id"], "attachment_version": 999}, headers=command())
            self.assertEqual(bad_version.json()["reason"], "VERSION_UNAVAILABLE")
            scorer.assert_not_called()

    def test_parallel_registration_normalizes_username(self):
        barrier = threading.Barrier(2, timeout=5)
        real_hash = accounts.PASSWORDS.hash

        def synchronize(password):
            barrier.wait()
            return real_hash(password)

        with patch("accounts.PASSWORDS", wraps=accounts.PASSWORDS) as hasher:
            hasher.hash.side_effect = synchronize
            with concurrent.futures.ThreadPoolExecutor() as pool:
                pairs = [(self.client, " Parallel "), (self.b, "PARALLEL")]
                futures = [pool.submit(client.post, "/api/auth/register", json={"username": name, "password": "example-password"})
                           for client, name in pairs]
                responses = [f.result() for f in futures]
        self.assertEqual(sorted(r.status_code for r in responses), [201, 409])
        duplicate = next(r for r in responses if r.status_code == 409)
        self.assertEqual(duplicate.json(), {"detail": "USERNAME_TAKEN"})
        self.assertNotIn("set-cookie", duplicate.headers)
        with app.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM users").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM auth_sessions").fetchone()[0], 1)
            row = conn.execute("SELECT username,password_hash FROM local_credentials").fetchone()
            self.assertEqual(row["username"], "parallel")
            self.assertTrue(row["password_hash"].startswith("$argon2id$"))

    def test_local_password_login_and_no_email_recovery(self):
        user = self.registered_client(self.client, "Demo_User")
        duplicate = self.b.post("/api/auth/register", json={"username": "  demo_USER  ", "password": "another-password"})
        self.assertEqual((duplicate.status_code, duplicate.json()["detail"]), (409, "USERNAME_TAKEN"))
        for username in ("demo_user", "absent"):
            result = self.b.post("/api/auth/login", json={"username": username, "password": "wrong-password"})
            self.assertEqual((result.status_code, result.json()["detail"]), (401, "INVALID_CREDENTIALS"))
        logged_in = self.b.post("/api/auth/login", json={"username": " DEMO_USER ", "password": "example-password"})
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        self.assertEqual(logged_in.json()["user"], {"id": user, "username": "demo_user"})
        for path in ("email/verify", "email/resend", "password/forgot", "password/reset"):
            self.assertEqual(self.b.post("/api/auth/" + path, json={}).status_code, 404)

    def test_preferences_revision_replay_clear_and_false(self):
        user = self.registered_client(self.client, "prefs")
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

    def test_memory_first_message_after_many_turns(self):
        self.registered_client(self.client,"history-owner")
        self.registered_client(self.b,"history-other")
        original=self.client.post("/api/chat/history-session/messages?stream=true",json={"text":"以后主要投前端开发"},headers=command()).json()
        self.assertEqual(original["reason"],"PROFILE_UPDATED")
        with app.db() as conn:
            for i in range(99):
                run=uuid.uuid4().hex
                conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,0)",(run,"history-session",uuid.uuid4().hex,"general_qa","succeeded",1,"MODEL_REPLIED"))
                conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)",(run,"history-session",run,"user",f"后续第{i}轮"))
        result=self.client.post("/api/chat/history-session/messages?stream=true",json={"text":"我第一轮说了什么？"},headers=command()).json()
        self.assertEqual(result["reason"],"HISTORY_RETRIEVED")
        history=self.client.get("/api/chat/history-session/messages").json()
        self.assertIn("以后主要投前端开发",history[-1]["text"])
        self.assertEqual(self.b.get("/api/chat/history-session/messages").status_code,404)
        first=self.client.get("/api/chat/history-session/history?limit=5").json()
        self.assertEqual(len(first["items"]),5)
        second=self.client.get("/api/chat/history-session/history",params={"before":first["next_before"],"limit":5}).json()
        self.assertLess(second["items"][-1]["sequence_no"],first["items"][0]["sequence_no"])
        self.assertEqual(self.b.get("/api/chat/history-session/history").status_code,404)

    def test_new_context_one_batch_and_explicit_language(self):
        self.registered_client(self.client, "context")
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
            original, upgraded = (Path(temp) / name for name in ("v7.sqlite3", "v9.sqlite3"))
            with sqlite3.connect(original) as conn:
                for n in range(1, 8):
                    conn.executescript((root / f"{n:03}.sql").read_text())
                conn.execute("INSERT INTO sessions VALUES('old-session',1)")
                conn.execute("INSERT INTO resume_library(id,active_version) VALUES('old-resume',1)")
                conn.execute("INSERT INTO resume_versions VALUES('old-resume',1,'Old title','Old body',1)")
            with sqlite3.connect(original) as old, sqlite3.connect(upgraded) as copy:
                old.backup(copy)
                copy.executescript((root / "008.sql").read_text())
                copy.executescript((root / "009.sql").read_text())
                self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], 9)
                self.assertIsNone(copy.execute("SELECT owner_user_id FROM sessions").fetchone()[0])
                self.assertIsNone(copy.execute("SELECT owner_user_id FROM resume_library").fetchone()[0])
                self.assertEqual(copy.execute("SELECT body FROM resume_versions").fetchone()[0], "Old body")
                self.assertEqual(copy.execute("PRAGMA foreign_key_check").fetchall(), [])
                old.backup(copy)
                self.assertEqual(copy.execute("PRAGMA user_version").fetchone()[0], 7)
                self.assertEqual(copy.execute("SELECT body FROM resume_versions").fetchone()[0], "Old body")

    def test_v8_legacy_ownership_is_preserved(self):
        root = Path(app.__file__).parent
        with sqlite3.connect(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            for n in range(1, 9):
                conn.executescript((root / f"{n:03}.sql").read_text())
            conn.execute("INSERT INTO users(id,created_at) VALUES('legacy',1)")
            conn.execute("""INSERT INTO user_identities(provider,provider_subject,user_id,email,email_lookup,verified_at)
                VALUES('provider','old-subject','legacy','old@example.test','old@example.test',1)""")
            conn.execute("INSERT INTO resume_library(id,active_version,owner_user_id) VALUES('private-resume',1,'legacy')")
            token_hash = digest("legacy-cookie")
            conn.execute("""INSERT INTO auth_sessions(token_digest,user_id,session_epoch,created_at,expires_at)
                VALUES(?,'legacy',0,1,9999999999)""", (token_hash,))
            conn.commit()
            conn.executescript((root / "009.sql").read_text())
            self.assertEqual(conn.execute("SELECT owner_user_id FROM resume_library").fetchone()[0], "legacy")
            self.assertEqual(conn.execute("SELECT provider_subject FROM user_identities").fetchone()[0], "old-subject")
            self.assertEqual(conn.execute("SELECT count(*) FROM local_credentials").fetchone()[0], 0)
            self.assertIsNone(session_actor(conn, token_hash))
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
