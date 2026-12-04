"""Opt-in live DeepSeek acceptance test.

Runs against the configured OpenAI-compatible endpoint. Never prints credentials
or raw prompts/model output. Uses a synthetic resume fixture and a temporary DB.
"""
import hashlib
import os
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient

import app


class LiveModelAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        missing = [name for name in ("XINGLV_MODEL_API_KEY", "XINGLV_MODEL_NAME")
                   if not os.getenv(name, "").strip()]
        if missing:
            raise RuntimeError("LIVE_MODEL_NOT_CONFIGURED: " + ", ".join(missing))
        cls.model_name = os.getenv("XINGLV_MODEL_NAME", "")
        cls.base_url = os.getenv("XINGLV_MODEL_BASE_URL", "https://api.deepseek.com")

    def test_real_rewrite_suggestion_apply_and_original_pdf_immutability(self):
        with tempfile.TemporaryDirectory(prefix="xinglv-live-acceptance-") as temp:
            db_patch = patch.object(app, "DATABASE", os.path.join(temp, "acceptance.sqlite"))
            db_patch.start()
            self.addCleanup(db_patch.stop)

            with fitz.open() as document:
                page = document.new_page()
                page.insert_text((40, 50), "工作经历", fontname="china-s")
                page.insert_text((40, 85), "星河科技有限公司  Python开发工程师  2021.03-2024.06", fontname="china-s")
                page.insert_text((40, 120), "使用Python和FastAPI建设内部服务，维护SQLite数据，支持团队日常业务流程。", fontname="china-s")
                page.insert_text((40, 155), "通过优化数据处理流程，减少重复人工操作。", fontname="china-s")
                original_pdf = document.tobytes()
            original_hash = hashlib.sha256(original_pdf).hexdigest()

            with TestClient(app.app) as client:
                uploaded = client.post(
                    "/api/uploads?session_id=live-model-acceptance",
                    files={"file": ("synthetic-resume.pdf", original_pdf, "application/pdf")},
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                )
                self.assertEqual(uploaded.status_code, 200, uploaded.text)
                source_id = uploaded.json()["id"]
                document_data = client.get(
                    f"/api/rewrite/live-model-acceptance/sources/{source_id}"
                )
                self.assertEqual(document_data.status_code, 200, document_data.text)
                sections = document_data.json()["sections"]
                section = next(
                    (item for item in sections if "星河科技有限公司" in item.get("text", "") or "星河科技有限公司" in item.get("title", "")),
                    None,
                )
                self.assertIsNotNone(section, "SYNTHETIC_FIXTURE_SECTION_NOT_FOUND")

                created = client.post(
                    "/api/rewrite/live-model-acceptance/runs",
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                    json={
                        "source_id": source_id,
                        "section_id": section["id"],
                        "version": 0,
                        "text": "请优化表达，保持所有事实、公司、职位、时间和技术栈不变。",
                        "shortcut_ids": ["concise", "emphasize_contribution"],
                        "confirmed": True,
                    },
                )
                self.assertEqual(created.status_code, 202, created.text)
                run_id = created.json()["run_id"]
                snapshot = client.get(
                    f"/api/rewrite/live-model-acceptance/runs/{run_id}"
                )
                self.assertEqual(snapshot.status_code, 200, snapshot.text)
                state = snapshot.json()
                self.assertEqual(
                    state["status"], "succeeded",
                    f"LIVE_REWRITE_FAILED reason={state.get('reason')} trace_id={state.get('trace_id')}",
                )

                suggestion_response = client.get(
                    f"/api/rewrite/live-model-acceptance/suggestions/{run_id}"
                )
                self.assertEqual(suggestion_response.status_code, 200, suggestion_response.text)
                suggestion = suggestion_response.json()
                self.assertTrue(suggestion.get("proposed", "").strip())
                self.assertEqual(suggestion.get("state"), "pending")

                applied = client.post(
                    f"/api/rewrite/live-model-acceptance/suggestions/{run_id}/commands",
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                    json={"action": "apply", "expected_version": 0},
                )
                self.assertEqual(applied.status_code, 200, applied.text)
                self.assertEqual(applied.json().get("version"), 1)

                original_response = client.get(f"/api/uploads/{source_id}/pdf")
                self.assertEqual(original_response.status_code, 200, original_response.text)
                after_hash = hashlib.sha256(original_response.content).hexdigest()
                self.assertEqual(after_hash, original_hash, "ORIGINAL_PDF_BYTES_CHANGED")

                print(
                    "LIVE_MODEL_ACCEPTANCE=PASS "
                    f"provider=deepseek model={self.model_name} "
                    f"base_url_host={self.base_url.split('/')[2] if '://' in self.base_url else 'configured'} "
                    f"trace_id={state.get('trace_id')} run_id={run_id} "
                    f"original_pdf_sha256={original_hash}"
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
