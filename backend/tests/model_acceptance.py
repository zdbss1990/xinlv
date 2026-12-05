"""Opt-in live DeepSeek acceptance test.

Runs against the configured OpenAI-compatible endpoint. Records only synthetic
resume candidates and diagnostic IDs. Uses a temporary DB.
"""
import hashlib
import json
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

    def test_real_tags_on_long_wrapped_project(self):
        original = """# 项目经历
项目描述：参与实验室训练控制台的前端维护。
项目业绩：
1. 用 vue-web-terminal、socket.io-client 和 KubernetesAPI 开发 IDE 内的远程 SSH 容器终端。
2. 基于 ECharts 封装图表，并在训练详情展示 GPU、NAS 和网络资源的实时监控。
3. 基于 Monaco Editor 实现 YAML 在线编辑，支持关键字查找和跳转。"""
        cases = [("highlight_results", ["highlight_results"]),
                 ("emphasize_contribution", ["emphasize_contribution"])]
        cases.extend((f"detailed-rephrase-{trial}", ["detailed", "rephrase"]) for trial in range(1, 6))
        with tempfile.TemporaryDirectory(prefix="xinglv-live-tags-") as temp, patch.object(
            app, "DATABASE", os.path.join(temp, "acceptance.sqlite")
        ), TestClient(app.app) as client:
            session = "live-tags"
            uploaded = client.post(f"/api/uploads?session_id={session}",
                                   files={"file": ("synthetic.md", original.encode(), "text/markdown")},
                                   headers={"Idempotency-Key": str(uuid.uuid4())})
            self.assertEqual(uploaded.status_code, 200)
            source = uploaded.json()["id"]
            section = next(section for section in client.get(f"/api/rewrite/{session}/sources/{source}").json()["sections"]
                           if "网络资源" in section["text"])
            for label, tags in cases:
                with self.subTest(label=label):
                    payload = {"source_id": source, "section_id": section["id"], "version": 0,
                               "shortcut_ids": tags, "confirmed": True}
                    if "tailor_to_job" in tags:
                        payload["jd"] = "前端工程师，负责 Vue 组件维护、数据图表和接口交互。"
                    started = time.monotonic()
                    created = client.post(f"/api/rewrite/{session}/runs", json=payload,
                                          headers={"Idempotency-Key": str(uuid.uuid4())})
                    self.assertEqual(created.status_code, 202, created.text)
                    run = created.json()["run_id"]
                    url = f"/api/rewrite/{session}/runs/{run}"
                    state = client.get(url).json()
                    stream = client.get(url + "/events").text.splitlines()
                    event_data = [json.loads(line[6:]) for line in stream if line.startswith("data: ")]
                    retry = next((event for event in event_data if event["reason"] == "MODEL_RETRYING"), None)
                    reply = next((message for message in client.get(f"/api/chat/{session}/messages").json()
                                  if message["suggestion_id"] == run), {})
                    print("LIVE_TAG_EVIDENCE=" + json.dumps({
                        "label": label, "tags": tags, "run_id": run,
                        "elapsed_ms": round((time.monotonic() - started) * 1000),
                        "first_terminal": retry["previous_reason"] if retry else state["reason"],
                        "final_terminal": state["reason"], "retry_count": int(bool(retry)),
                        "event_ids": [int(line[4:]) for line in stream if line.startswith("id: ")],
                        "input": section["text"], "candidate": reply.get("text"),
                        "review_findings": reply.get("review_findings"), "metric_hints": reply.get("metric_hints"),
                        "paragraph_evidence": reply.get("paragraph_evidence"),
                    }, ensure_ascii=False), flush=True)
                    self.assertEqual(state["reason"], "SUGGESTION_READY")
                    self.assertEqual(reply.get("suggestion_state"), "pending")

    def test_real_employment_combinations(self):
        # Fictional public fixture. Private uploaded resumes stay local.
        employment = """# 工作经历
工作描述：负责虚构实验平台的前端技术选型、架构及交互实现。
业绩：
1. 和设计及后端制定接口，完成联调。
2. 完成前端展示与交互，优化页面响应。
3. 对前端小组人员进行任务分配和排期。
4. 对项目后期维护、bug 的修改。"""
        tags = ["highlight_results", "quantify"]
        cases = [("A", tags + ["emphasize_contribution", "detailed"]), ("B", tags)]
        with tempfile.TemporaryDirectory(prefix="xinglv-live-employment-") as temp, patch.object(
            app, "DATABASE", os.path.join(temp, "acceptance.sqlite")
        ), TestClient(app.app) as client:
            session = "live-employment"
            def headers():
                return {"Idempotency-Key": str(uuid.uuid4())}
            uploaded = client.post(f"/api/uploads?session_id={session}", headers=headers(),
                                   files={"file": ("synthetic.md", employment.encode(), "text/markdown")})
            self.assertEqual(uploaded.status_code, 200)
            source = uploaded.json()["id"]
            sections = client.get(f"/api/rewrite/{session}/sources/{source}").json()["sections"]
            section = next(item for item in sections if "任务分配" in item["text"])
            for label, shortcut_ids in cases:
                for attempt in range(1, 6):
                    with self.subTest(combo=label, attempt=attempt):
                        result = client.post(f"/api/rewrite/{session}/runs", headers=headers(), json={
                            "source_id": source, "section_id": section["id"], "version": 0,
                            "shortcut_ids": shortcut_ids, "confirmed": True,
                        })
                        self.assertEqual(result.status_code, 202)
                        run = result.json()["run_id"]
                        data = client.get(f"/api/rewrite/{session}/runs/{run}/diagnostics").json()
                        reply = next((m for m in client.get(f"/api/chat/{session}/messages").json()
                                      if m.get("suggestion_id") == run), {})
                        print("LIVE_EMPLOYMENT_EVIDENCE=" + json.dumps({
                            "combo": label, "sample": attempt, "run_id": run, "input": section["text"],
                            "final": data["reason"], "draft": reply.get("text"),
                            "findings": reply.get("review_findings"), "attempts": data["attempts"],
                        }, ensure_ascii=False), flush=True)
                        self.assertEqual(data["reason"], "SUGGESTION_READY")
                        draft = reply["text"].casefold()
                        self.assertTrue(any(word in draft for word in ("任务分配", "分配任务", "分工")))
                        self.assertTrue(any(word in draft for word in ("排期", "进度安排")))
                        self.assertIn("维护", draft)
                        self.assertTrue(any(word in draft for word in ("bug", "缺陷", "故障", "问题修复")))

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
                        "shortcut_ids": ["concise"],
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

                events_url = f"/api/rewrite/live-model-acceptance/runs/{run_id}/events"
                events_response = client.get(events_url)
                self.assertEqual(events_response.status_code, 200)
                events = [json.loads(line[6:]) for line in events_response.text.splitlines() if line.startswith("data: ")]
                deltas = [event["delta"] for event in events if event.get("event_type") == "token_delta" and event["generation"] == state["generation"]]
                self.assertGreater(len(deltas), 1, "LIVE_STREAM_DID_NOT_DELIVER_MULTIPLE_DELTAS")
                from rewrite import editable_units
                units = editable_units(section["text"])
                assembled = suggestion["proposed"].splitlines()
                self.assertEqual("".join(deltas).strip().splitlines(),
                                 [assembled[index][len(prefix):].strip() for index, prefix in units.values()])
                self.assertEqual(events[-1]["reason"], "SUGGESTION_READY")

                applied = client.post(
                    f"/api/rewrite/live-model-acceptance/suggestions/{run_id}/commands",
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                    json={"action": "apply", "expected_version": 0},
                )
                self.assertEqual(applied.status_code, 200, applied.text)
                self.assertEqual(applied.json().get("version"), 1)

                updated_document = client.get(f"/api/rewrite/live-model-acceptance/sources/{source_id}").json()
                self.assertEqual(updated_document["version"], 1)
                updated_section = next(item for item in updated_document["sections"] if item["id"] == section["id"])
                self.assertTrue(updated_section["text"] == suggestion["proposed"], "VERSION_DID_NOT_CONTAIN_SUGGESTION")
                self.assertTrue(updated_section["native_replacement"])
                self.assertEqual(client.get(f"/api/rewrite/live-model-acceptance/sources/{source_id}/pdf/1").status_code, 200)

                undone = client.post(
                    f"/api/rewrite/live-model-acceptance/suggestions/{run_id}/commands",
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                    json={"action": "undo", "expected_version": 1},
                )
                self.assertEqual(undone.status_code, 200, undone.text)
                restored = client.get(f"/api/rewrite/live-model-acceptance/sources/{source_id}").json()
                self.assertEqual(restored["version"], 2)
                restored_section = next(item for item in restored["sections"] if item["id"] == section["id"])
                self.assertTrue(restored_section["text"] == section["text"], "UNDO_DID_NOT_RESTORE_SOURCE")

                original_response = client.get(f"/api/uploads/{source_id}/pdf")
                self.assertEqual(original_response.status_code, 200, original_response.text)
                after_hash = hashlib.sha256(original_response.content).hexdigest()
                self.assertEqual(after_hash, original_hash, "ORIGINAL_PDF_BYTES_CHANGED")

                for label, payload in (
                    ("general", {"text": "请用一句话解释为什么配置管理需要版本记录。"}),
                    ("attachment", {"text": "请根据附件，用一句话概括这段经历。", "attachment": source_id,
                                    "attachment_version": 1}),
                ):
                    chat = client.post("/api/chat/live-model-acceptance/messages?stream=true", json=payload,
                                       headers={"Idempotency-Key": str(uuid.uuid4())})
                    self.assertEqual(chat.status_code, 200, chat.text)
                    chat_run = chat.json()["run_id"]
                    chat_events = client.get(f"/api/chat/live-model-acceptance/runs/{chat_run}/events")
                    self.assertEqual(chat_events.status_code, 200)
                    chat_data = [json.loads(line[6:]) for line in chat_events.text.splitlines() if line.startswith("data: ")]
                    self.assertEqual(chat_data[-1]["reason"], "MODEL_REPLIED", str(chat_data[-1]))
                    parts = [event["delta"] for event in chat_data if "delta" in event]
                    self.assertGreater(len(parts), 1)
                    chat_history = client.get("/api/chat/live-model-acceptance/messages").json()
                    actual = [m for m in chat_history if m["id"] == chat_run][0]
                    self.assertEqual(actual["chat_attachment_version"], payload.get("attachment_version"))
                    self.assertTrue(chat_history[-1]["text"] == "".join(parts), "LIVE_CHAT_TEXT_MISMATCH")
                    print(f"LIVE_CHAT_ACCEPTANCE=PASS scenario={label} run_id={chat_run} stream_deltas={len(parts)}")

                print(
                    "LIVE_MODEL_ACCEPTANCE=PASS "
                    f"provider=deepseek model={self.model_name} "
                    f"base_url_host={self.base_url.split('/')[2] if '://' in self.base_url else 'configured'} "
                    f"trace_id={state.get('trace_id')} run_id={run_id} "
                    f"stream_deltas={len(deltas)} applied_version=1 undone_version=2 original_pdf_sha256={original_hash}"
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
