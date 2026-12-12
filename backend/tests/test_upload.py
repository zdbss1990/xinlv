import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import uuid
from zipfile import ZipFile
from unittest.mock import patch

import fitz
from account_fixtures import TestClient

import app


def pdf_bytes():
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 50), "Xinglv integration fixture")
        doc.new_page()
        return doc.tobytes()


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        config = patch.object(app, "DATABASE", os.path.join(self.temp.name, "test.db"))
        config.start()
        self.addCleanup(config.stop)

    def send(self, client, data, key):
        return client.post("/api/uploads?session_id=test", files={"file": ("resume.pdf", data)},
                           headers={"Idempotency-Key": key})

    def command(self, client, run, action):
        response = client.post(f"/api/uploads/{run}/commands", json={"action": action},
                               headers={"Idempotency-Key": str(uuid.uuid4())})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_preview_restart_and_idempotency(self):
        key = str(uuid.uuid4())
        data = pdf_bytes()
        with TestClient(app.app) as client:
            created = self.send(client, data, key).json()
            run = created["id"]
            self.assertEqual(self.send(client, data, key).json()["id"], run)
            self.assertEqual(self.send(client, data + b"x", key).status_code, 409)
            self.assertEqual(self.send(client, b"invalid", str(uuid.uuid4())).status_code, 415)
            preview = client.get(f"/api/uploads/{run}/pdf").content
            with fitz.open(stream=preview, filetype="pdf") as document:
                self.assertEqual(document.page_count, 2)
        with TestClient(app.app) as client:
            self.assertEqual(client.get(f"/api/uploads/{run}/pdf").content, preview)
            state = client.get("/api/sessions/test/uploads").json()
            self.assertEqual(len(state), 1)
            self.assertEqual(state[0]["text_pages"], 1)
        with sqlite3.connect(app.DATABASE) as conn:
            node = conn.execute("SELECT input_ref,elapsed_ms,reason,status FROM nodes").fetchone()
            events = conn.execute("SELECT id,payload FROM events ORDER BY id").fetchall()
            states = [json.loads(payload) for _, payload in events]
            self.assertEqual(states[0]["status"], "running")
            self.assertEqual(states[-1]["status"], "ready")
            progress = [state["progress"] for state in states[1:-1]]
            self.assertTrue(all(item["stage"] == "parse_pages" and item["total"] == 2 for item in progress))
            completed = [item["completed"] for item in progress]
            self.assertEqual(completed, sorted(set(completed)))
            self.assertEqual((completed[0], completed[-1]), (0, 2))
            self.assertEqual(node[0], f"upload:{run}")
            print(json.dumps({"trace_id": created["trace_id"], "node": node,
                              "events": [(i, json.loads(p)["status"]) for i, p in events]}))

    def test_text_and_docx_draft(self):
        package = io.BytesIO()
        with ZipFile(package, "w") as archive:
            archive.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
              <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
              <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
              </Types>""")
            archive.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
              <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
              </Relationships>""")
            archive.writestr("word/document.xml", """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body><w:p><w:r><w:t>Resume sample</w:t></w:r></w:p></w:body></w:document>""")
        for name, content, anchor, expected in [
            ("resume.md", "\n# 项目".encode(), "line:2", "# 项目"),
            ("resume.docx", package.getvalue(), "paragraph:1", "Resume sample"),
        ]:
            with self.subTest(file=name), TestClient(app.app) as client:
                response = client.post("/api/uploads?session_id=format", files={"file": (name, content)},
                                       headers={"Idempotency-Key": str(uuid.uuid4())})
                run = response.json()["id"]
                state = client.get(f"/api/uploads/{run}").json()
                self.assertEqual(state["status"], "ready")
                self.assertEqual(client.get(f"/api/uploads/{run}/draft").json()["blocks"],
                                 [{"anchor": anchor, "text": expected}])
                if state["has_pdf"]:
                    with fitz.open(stream=client.get(f"/api/uploads/{run}/pdf").content, filetype="pdf") as doc:
                        self.assertEqual(doc.page_count, 1)
                print(json.dumps({"file": name, "trace_id": state["trace_id"],
                                  "reason": state["reason"], "has_pdf": state["has_pdf"]}))
                self.command(client, run, "remove")
                self.assertEqual(client.get(f"/api/uploads/{run}/draft").status_code, 404)

    def test_pdf_checkpoint_survives_restart_and_is_cleared_on_completion(self):
        data = pdf_bytes()
        with TestClient(app.app) as client, patch.object(app, "process"):
            run = self.send(client, data, str(uuid.uuid4())).json()["id"]
            with fitz.open(stream=data, filetype="pdf") as pdf:
                first = app.extract_pdf_blocks(pdf[0], 1)
            self.assertTrue(app.save_pdf_page(run, 1, 0, 2, []))
            self.assertTrue(app.save_pdf_page(run, 1, 1, 2, first))
            self.assertEqual(client.get(f"/api/uploads/{run}").json()["progress"]["completed"], 1)
        with TestClient(app.app) as client, patch.object(app, "extract_pdf_blocks", wraps=app.extract_pdf_blocks) as extract:
            paused = client.get(f"/api/uploads/{run}").json()
            self.assertEqual((paused["status"], paused["reason"], paused["progress"]["completed"]), ("paused", "WORKER_RESTART", 1))
            self.assertFalse(app.save_pdf_page(run, 1, 2, 2, []))
            resumed = self.command(client, run, "resume")
            self.assertEqual(resumed["progress"]["completed"], 1)
            self.assertEqual([call.args[1] for call in extract.call_args_list], [2])
            state = client.get(f"/api/uploads/{run}").json()
            self.assertEqual((state["status"], state["pages"], state["text_pages"]), ("ready", 2, 1))
            self.assertEqual(client.get(f"/api/uploads/{run}/draft").json()["blocks"], first)
            with app.db() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM upload_page_checkpoints WHERE run_id=?", (run,)).fetchone()[0], 0)
                progress = [json.loads(row[0])["progress"]["completed"] for row in conn.execute("SELECT payload FROM events WHERE run_id=? ORDER BY id", (run,)) if "progress" in json.loads(row[0])]
                self.assertEqual(progress, sorted(progress))
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 10)

    def test_pause_resume_stop_and_remove_with_in_flight_parse(self):
        real_open = fitz.open
        entered, release = threading.Event(), threading.Event()

        def blocked_open(*args, **kwargs):
            if threading.current_thread().name == "AnyIO worker thread":
                entered.set()
                if not release.wait(10):
                    raise RuntimeError("Test latch timed out")
            return real_open(*args, **kwargs)

        for final_action in ("resume", "stop", "remove"):
            entered.clear()
            release.clear()
            data = pdf_bytes()
            with TestClient(app.app) as client, patch.object(app.fitz, "open", blocked_open):
                uploader = threading.Thread(target=self.send, args=(client, data, str(uuid.uuid4())))
                uploader.start()
                try:
                    self.assertTrue(entered.wait(5))
                    run = client.get("/api/sessions/test/uploads").json()[0]["id"]
                    self.assertEqual(self.command(client, run, "pause")["status"], "paused")
                    self.assertEqual(client.get(f"/api/uploads/{run}/pdf").status_code, 404)
                    if final_action != "resume":
                        self.command(client, run, final_action)
                finally:
                    release.set()
                    uploader.join(10)
                if final_action == "resume":
                    self.command(client, run, "resume")
                state = client.get(f"/api/uploads/{run}").json()
                self.assertEqual(state["status"], "ready" if final_action == "resume" else "cancelled")
                with sqlite3.connect(app.DATABASE) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT reason FROM nodes WHERE run_id=? AND generation=1", (run,)
                    ).fetchone()[0], "STALE_GENERATION")


if __name__ == "__main__":
    unittest.main()
