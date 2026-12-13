import os
import sqlite3
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import app
from account_fixtures import TestClient
from rewrite import Candidate


def key():
    return {"Idempotency-Key": str(uuid.uuid4())}


class JobDescriptionCardTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.object(app, "DATABASE", os.path.join(directory.name, "jd.sqlite3"))
        config.start()
        self.addCleanup(config.stop)
        self.client = self.enterContext(TestClient(app.app))
        self.session = "jd-session"
        source = self.client.post(f"/api/uploads?session_id={self.session}", headers=key(),
                                  files={"file": ("resume.txt", b"React 40%")}).json()["id"]
        section = self.client.get(f"/api/rewrite/{self.session}/sources/{source}").json()["sections"][0]
        self.request = {"source_id": source, "section_id": section["id"], "version": 0,
                        "confirmed": True, "text": "帮我顺一下提到岗位的这段", "shortcut_ids": ["concise"]}
        self.model = self.enterContext(patch("rewrite.rewrite_candidate", return_value=(
            "MODEL_REPLIED", Candidate(text="React 40%", evidence=["React 40%"], concerns=[])
        )))

    def create(self, **overrides):
        response = self.client.post(f"/api/rewrite/{self.session}/runs", headers=key(),
                                    json={**self.request, **overrides})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["run_id"]

    def snapshot(self, run):
        return self.client.get(f"/api/rewrite/{self.session}/runs/{run}").json()

    def test_general_and_provided_jd_do_not_wait(self):
        with patch("chat.model_reply", return_value=("MODEL_REPLIED", "直接回答")):
            ordinary = self.client.post(f"/api/chat/{self.session}/messages", headers=key(),
                                        json={"text": "什么是岗位？"}).json()
        self.assertEqual(ordinary["status"], "succeeded")
        general = self.create()
        self.assertEqual(self.snapshot(general)["jd_requested"], 0)
        self.assertEqual(self.snapshot(general)["status"], "succeeded")

        target = self.create(text="按目标岗位优化项目\n岗位描述：React engineer",
                             shortcut_ids=["tailor_to_job"])
        self.assertEqual(self.snapshot(target)["jd_requested"], 0)
        self.assertEqual(self.snapshot(target)["status"], "succeeded")
        self.assertEqual(self.model.call_args.args[2], "React engineer")
        self.assertNotIn("React engineer", self.model.call_args.args[1])
        waiting = self.create(text="请结合 JD 精简")
        self.assertEqual(self.snapshot(waiting)["status"], "waiting_input")

    def test_general_override_preserves_other_requirements_and_trace(self):
        run = self.create(text="请结合 JD 改写并保留 React", shortcut_ids=["tailor_to_job", "concise"])
        self.assertEqual(self.snapshot(run)["reason"], "JD_REQUIRED")
        self.model.assert_not_called()
        path = f"/api/rewrite/{self.session}/runs/{run}/commands"
        payload = {"action": "continue_general", "generation": 1}
        self.assertEqual(self.client.post(path.replace(self.session, "other"), headers=key(), json=payload).status_code, 404)
        command_key = key()
        with self.assertLogs("uvicorn.error", level="INFO") as output:
            result = self.client.post(path, headers=command_key, json=payload)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.client.post(path, headers=command_key, json=payload).json(), result.json())
        self.assertEqual(self.client.post(path, headers=key(), json=payload).status_code, 409)
        state = self.snapshot(run)
        self.assertEqual((state["id"], state["effective_mode"], state["status"], state["jd_action"]),
                         (run, "general", "succeeded", "continue_general"))
        self.model.assert_called_once()
        prompt = self.model.call_args.args[1]
        self.assertIn("删除冗余，保留关键事实", prompt)
        self.assertIn("concise", prompt)
        self.assertNotIn("tailor_to_job", prompt)
        self.assertIn("保留 React", prompt)
        self.assertNotIn("结合已提供的岗位 JD", prompt)
        self.assertIsNone(self.model.call_args.args[2])
        trace = "\n".join(output.output)
        self.assertIn('"effective_mode": "general"', trace)
        self.assertIn('"node": "continue_general"', trace)
        self.assertNotIn("React", trace)
        self.assertIn(self.snapshot(run)["trace_id"], trace)

    def test_supply_and_cancel_race(self):
        run = self.create(shortcut_ids=["tailor_to_job"])
        path = f"/api/rewrite/{self.session}/runs/{run}/commands"
        actions = [{"action": "supply_jd", "generation": 1, "jd": "Secret JD content"},
                   {"action": "cancel", "generation": 1}]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda body: self.client.post(path, headers=key(), json=body), actions))
        self.assertEqual(sorted(item.status_code for item in results), [200, 409])
        final = self.snapshot(run)
        self.assertIn(final["status"], {"succeeded", "cancelled"})
        with sqlite3.connect(app.DATABASE) as conn:
            suggestions = conn.execute("SELECT count(*) FROM rewrite_suggestions WHERE id=?", (run,)).fetchone()[0]
        self.assertEqual(suggestions, int(final["status"] == "succeeded"))

        cancelled = self.create(shortcut_ids=["tailor_to_job"])
        cancel_path = f"/api/rewrite/{self.session}/runs/{cancelled}/commands"
        self.assertEqual(self.client.post(cancel_path, headers=key(), json=actions[1]).status_code, 200)
        self.assertEqual(self.client.post(cancel_path, headers=key(), json={**actions[0], "generation": 2}).status_code, 409)
        self.assertEqual(self.snapshot(cancelled)["jd_action"], "cancel")
