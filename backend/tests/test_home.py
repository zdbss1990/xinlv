import os
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

import app


class HomeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.object(app, "DATABASE", os.path.join(directory.name, "home.sqlite3"))
        config.start()
        self.addCleanup(config.stop)

    @staticmethod
    def key():
        return {"Idempotency-Key": str(uuid.uuid4())}

    def test_resume_versions_and_active_index(self):
        with TestClient(app.app) as client:
            self.assertEqual(client.get("/api/resumes").json(), [])
            command = {"title": "测试简历", "body": "React frontend\n\nProject Web", "version": 0}
            key = self.key()
            saved = client.put("/api/resumes/resume1", json=command, headers=key)
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(client.put("/api/resumes/resume1", json=command, headers=key).json(), saved.json())
            self.assertEqual(client.put("/api/resumes/resume1", json=command, headers=self.key()).status_code, 409)
            second = client.put("/api/resumes/resume1", json={**command, "body": "Python worker", "version": 1}, headers=self.key())
            self.assertEqual(second.json()["version"], 2)
            with sqlite3.connect(app.DATABASE) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM resume_versions").fetchone()[0], 2)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM resume_search WHERE resume_search MATCH 'Python'").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM resume_search WHERE resume_search MATCH 'React'").fetchone()[0], 0)
            self.assertEqual(client.delete("/api/resumes/resume1?version=1").status_code, 409)
            self.assertEqual(client.delete("/api/resumes/resume1?version=2").status_code, 200)
        with TestClient(app.app) as client:
            self.assertEqual(client.get("/api/resumes").json(), [])
            with sqlite3.connect(app.DATABASE) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM resume_search").fetchone()[0], 0)

    def test_chat_without_model_and_explicit_preview_binding(self):
        with patch.dict(os.environ, {"XINGLV_MODEL_BASE_URL": ""}), TestClient(app.app) as client:
            key = self.key()
            command = {"text": "Python 是什么？"}
            reply = client.post("/api/chat/session/messages", json=command, headers=key).json()
            self.assertEqual(reply["reason"], "MODEL_UNCONFIGURED")
            self.assertEqual(client.post("/api/chat/session/messages", json=command, headers=key).json(), reply)
            self.assertEqual(len(client.get("/api/chat/session/messages").json()), 2)
            upload = client.post("/api/uploads?session_id=session", files={"file": ("resume.txt", b"React resume")},
                                 headers=self.key()).json()
            query = {"text": "预览这份简历", "attachment": upload["id"]}
            unauthorized = client.post("/api/chat/another/messages", json=query, headers=self.key()).json()
            self.assertEqual(unauthorized["reason"], "ATTACHMENT_UNAVAILABLE")
            preview = client.post("/api/chat/session/messages", json=query, headers=self.key()).json()
            self.assertEqual(preview["attachment"], upload["id"])
            self.assertEqual(preview["reason"], "PREVIEW_AVAILABLE")
            self.assertEqual(len(client.get("/api/sessions/session/uploads").json()), 1)
            print({"chat_trace": reply["trace_id"], "preview_trace": preview["trace_id"]})
        with TestClient(app.app) as client:
            self.assertEqual(len(client.get("/api/chat/session/messages").json()), 4)

    def test_chat_uses_only_selected_resume_blocks(self):
        with TestClient(app.app) as client:
            upload = client.post("/api/uploads?session_id=session",
                                 files={"file": ("resume.txt", b"Selected experience\nUnselected experience")},
                                 headers=self.key()).json()
            draft = client.get(f"/api/uploads/{upload['id']}/draft").json()
            command = {
                "text": "请评价这段经历",
                "attachment": upload["id"],
                "anchors": [draft["blocks"][0]["anchor"]],
            }
            with patch("chat.model_reply", return_value=("TEST", "测试回答")) as model:
                response = client.post("/api/chat/session/messages", json=command, headers=self.key())
                self.assertEqual(response.status_code, 200)
                self.assertEqual(model.call_args.args[2], "Selected experience")
                missing = client.post("/api/chat/session/messages",
                                      json={**command, "anchors": ["unknown"]},
                                      headers=self.key())
                self.assertEqual(missing.json()["reason"], "ANCHOR_UNAVAILABLE")
                model.assert_called_once()
