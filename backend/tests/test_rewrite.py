import asyncio
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import fitz
from account_fixtures import TestClient

import app
from rewrite import Candidate, CandidateTextStreamer, assemble_candidate, editable_units, semantic_pdf_text, same_structure, structure_mismatch


def key(value=None):
    return {"Idempotency-Key": value or str(uuid.uuid4())}


class RewriteTest(unittest.TestCase):
    def setUp(self):
        policy = patch.dict(os.environ, {"XINGLV_REWRITE_POLICY":"legacy"})
        policy.start()
        self.addCleanup(policy.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = patch.object(app, "DATABASE", os.path.join(directory.name, "rewrite.sqlite"))
        database.start()
        self.addCleanup(database.stop)

    def upload(self, client):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 50), "Project baseline")
            page = pdf.new_page()
            page.insert_text((40, 50), "React 40%")
            self.original = pdf.tobytes()
        source = client.post("/api/uploads?session_id=session",
                             files={"file": ("resume.pdf", self.original)}, headers=key()).json()["id"]
        self.doc = f"/api/rewrite/session/sources/{source}"
        sections = client.get(self.doc).json()["sections"]
        section = next(item for item in sections if item["text"] == "React 40%")
        self.assertEqual(section["page"], 2)
        self.assertEqual({region["page"] for region in section["regions"]}, {2})
        self.request = {"source_id": source, "section_id": section["id"], "confirmed": True,
                        "version": 0, "text": "更简洁"}
        self.source = source

    def create(self, client, **overrides):
        response = client.post("/api/rewrite/session/runs", json={**self.request, **overrides}, headers=key())
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["run_id"]

    def action(self, client, run, action, version, headers=None):
        return client.post(f"/api/rewrite/session/suggestions/{run}/commands",
                           json={"action": action, "expected_version": version}, headers=headers or key())

    @staticmethod
    def candidate():
        return "MODEL_REPLIED", Candidate(text="React 40%", evidence=["React 40%"], concerns=[])

    def test_apply_undo_conflict_and_original(self):
        revised = ("MODEL_REPLIED", Candidate(text="40% React",
                                                evidence=["React 40%"], concerns=[]))
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate", return_value=revised) as model:
            self.upload(client)
            run = self.create(client)
            older = self.create(client)
            history = client.get("/api/chat/session/messages").json()
            suggestion = client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(next(msg["text"] for msg in history if msg["suggestion_id"] == run), suggestion["proposed"])
            command = key()
            applied = self.action(client, run, "apply", 0, command)
            self.assertEqual(applied.json()["version"], 1, applied.text)
            updated_document = client.get(self.doc).json()
            updated_section = next(item for item in updated_document["sections"] if item["id"] == self.request["section_id"])
            original_section = next(item for item in updated_document["original_sections"] if item["id"] == self.request["section_id"])
            self.assertEqual(updated_section["text"], "40% React")
            self.assertEqual(original_section["text"], "React 40%")
            self.assertEqual(self.action(client, run, "apply", 0, command).json(), applied.json())
            self.assertEqual(self.action(client, older, "apply", 1).status_code, 409)
            self.assertEqual(self.action(client, run, "undo", 1).json()["version"], 2)
            undone_document = client.get(self.doc).json()
            self.assertEqual(next(item for item in undone_document["sections"] if item["id"] == self.request["section_id"])["text"], suggestion["before_text"])
            self.assertEqual(next(item for item in undone_document["original_sections"] if item["id"] == self.request["section_id"])["text"], suggestion["before_text"])
            self.assertEqual(client.get(f"/api/uploads/{self.source}/pdf").content, self.original)
            self.assertEqual(model.call_count, 2)
            with sqlite3.connect(app.DATABASE) as conn:
                trace = conn.execute("SELECT trace_id FROM runs WHERE id=?", (run,)).fetchone()[0]
                nodes = conn.execute("SELECT name,input_ref FROM nodes WHERE run_id=?", (run,)).fetchall()
                self.assertEqual(len(nodes), 7)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM resume_versions").fetchone()[0], 2)
            print(json.dumps({"trace_id": trace, "nodes": [node[0] for node in nodes], "new_version": 2}))

    def test_upload_history_keeps_one_card_and_deletes_linked_version(self):
        revised = Candidate(text="40% React", evidence=["React 40%"], concerns=[])
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate", return_value=("MODEL_REPLIED", revised)):
            self.upload(client)
            another = client.post("/api/uploads?session_id=other",
                                  files={"file": ("resume.pdf", self.original)}, headers=key()).json()["id"]
            gallery = "/api/uploads?session_id=session&session_id=other"
            self.assertEqual({item["id"] for item in client.get(gallery).json()}, {self.source, another})
            self.assertEqual([item["id"] for item in client.get("/api/uploads?session_id=session").json()], [self.source])
            run = self.create(client)
            self.assertEqual(self.action(client, run, "apply", 0).json()["version"], 1)
            matching = [item for item in client.get(gallery).json() if item["id"] == self.source]
            self.assertEqual([item["version"] for item in matching], [1])
            self.assertGreater(matching[0]["uploaded_at"], 0)
            remove = f"/api/uploads/{self.source}/commands"
            self.assertEqual(client.post(remove, json={"action": "remove", "expected_version": 0},
                                         headers=key()).status_code, 409)
            command_key = key()
            body = {"action": "remove", "expected_version": 1}
            result = client.post(remove, json=body, headers=command_key)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(client.post(remove, json=body, headers=command_key).json(), result.json())
            self.assertEqual([item["id"] for item in client.get(gallery).json()], [another])
            self.assertEqual(client.get("/api/resumes").json(), [])
            self.assertEqual(client.get(f"/api/uploads/{self.source}/pdf").status_code, 404)
            self.assertEqual(client.get(f"/api/uploads/{another}/pdf").status_code, 200)

    def test_tag_rewrites_wrapped_pdf_item_and_undo_restores_original(self):
        with fitz.open() as pdf:
            page = pdf.new_page()
            for index, line in enumerate(["项目经历", "示例项目  2024.01-2024.06", "项目描述：维护前端服务。",
                                          "项目业绩：", "1. 使用 AntV G6 绘制节点图，",
                                          "点击节点展示表格数据。", "2. 维护项目版本。"]):
                page.insert_text((40, 45 + index * 22), line, fontname="china-s")
            original_pdf = pdf.tobytes()

        async def model(prompt, source, emit):
            self.assertIn("1. 使用 AntV G6 绘制节点图，点击节点展示表格数据。", source)
            self.assertIn("完整的写作单位", prompt)
            revised = source.replace("使用 AntV G6 绘制节点图，点击节点展示表格数据。",
                                     "点击 AntV G6 节点查看表格数据。")
            units = editable_units(source)
            payload = json.dumps({"evidence": ["点击节点展示表格数据。"], "unit_ids": list(units),
                                  "text": "\n".join(revised.splitlines()[index][len(prefix):].strip()
                                                    for index, prefix in units.values()), "concerns": []},
                                 ensure_ascii=False)
            emit(payload[:40])
            emit(payload[40:])

        with TestClient(app.app) as client, patch("chat.stream_model_reply", side_effect=model):
            source = client.post("/api/uploads?session_id=session",
                                 files={"file": ("resume.pdf", original_pdf)}, headers=key()).json()["id"]
            doc = f"/api/rewrite/session/sources/{source}"
            initial = client.get(doc).json()["sections"]
            section = next(section for section in initial if "点击节点展示表格数据。" in section["text"])
            self.request = {"source_id": source, "section_id": section["id"], "confirmed": True,
                            "version": 0, "shortcut_ids": ["concise"]}
            run = self.create(client)
            reply = next(msg for msg in client.get("/api/chat/session/messages").json() if msg["suggestion_id"] == run)
            self.assertEqual(reply["suggestion_state"], "pending", reply)
            self.assertIn("绘制节点图，点击节点", reply["comparison_before"])
            self.assertEqual(reply["before_text"], section["text"])
            self.assertEqual(self.action(client, run, "apply", 0).json()["version"], 1)
            after = client.get(doc).json()["sections"]
            self.assertEqual(after, [{**item, "text": reply["text"], "native_replacement": True} if item["id"] == section["id"] else item
                                     for item in initial])
            applied = client.get(doc + "/pdf/1")
            self.assertEqual(applied.status_code, 200)
            with fitz.open(stream=applied.content, filetype="pdf") as rendered:
                new_text = rendered[0].get_text()
                self.assertNotIn("使用 AntV G6 绘制", new_text)
                self.assertIn("维护项目版本。", new_text)
                spans = [span for block in rendered[0].get_text("dict")["blocks"]
                         for line in block.get("lines", []) for span in line["spans"]]
                replacement = next(span for span in spans if "点击 AntV G6" in span["text"])
                self.assertAlmostEqual(replacement["origin"][0], 40, places=1)
                self.assertAlmostEqual(replacement["origin"][1], 45 + 4 * 22, places=1)
                self.assertAlmostEqual(replacement["size"], 11, places=1)
            self.assertEqual(self.action(client, run, "undo", 1).json()["version"], 2)
            self.assertEqual(client.get(doc).json()["sections"], initial)
            self.assertEqual(client.get(doc + "/pdf/2").content, original_pdf)
            self.assertEqual(client.get(f"/api/uploads/{source}/pdf").content, original_pdf)

    def test_pdf_oversized_candidate_blocks_confirmation_without_changing_version(self):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 45), "个人优势", fontname="china-s")
            page.insert_text((40, 85), "维护前端页面。", fontname="china-s")
            original_pdf = pdf.tobytes()
        revised = Candidate(text="维护前端页面，" + "持续维护页面。" * 30,
                            evidence=["维护前端页面。"], concerns=[])
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate",
                                                 return_value=("MODEL_REPLIED", revised)):
            source = client.post("/api/uploads?session_id=session",
                                 files={"file": ("resume.pdf", original_pdf)}, headers=key()).json()["id"]
            doc = f"/api/rewrite/session/sources/{source}"
            section = client.get(doc).json()["sections"][0]
            self.request = {"source_id": source, "section_id": section["id"], "confirmed": True,
                            "version": 0, "shortcut_ids": ["rephrase"]}
            run = self.create(client)
            reply = next(msg for msg in client.get("/api/chat/session/messages").json() if msg["suggestion_id"] == run)
            self.assertEqual(reply["suggestion_state"], "needs_review")
            self.assertEqual(reply["review_findings"][0]["code"], "PDF_LAYOUT_UNSAFE")
            self.assertEqual(self.action(client, run, "apply", 0).status_code, 409)
            self.assertEqual(client.get(doc).json()["version"], 0)

    def test_wait_restart_replay_and_race(self):
        def revise_current(original, *_, **__):
            revised = "40% React" if original == "React 40%" else "React 40%"
            return "MODEL_REPLIED", Candidate(text=revised, evidence=[original], concerns=[])

        with patch("rewrite.rewrite_candidate", side_effect=revise_current) as model:
            with TestClient(app.app) as client:
                self.upload(client)
                run = self.create(client, text="请结合 JD 修改")
                snapshot = client.get(f"/api/rewrite/session/runs/{run}").json()
                self.assertEqual(snapshot["status"], "waiting_input")
                model.assert_not_called()
            with TestClient(app.app) as client:
                path = f"/api/rewrite/session/runs/{run}"
                self.assertEqual(client.get(path).json()["status"], "waiting_input")
                command = key()
                payload = {"action": "supply_jd", "generation": snapshot["generation"], "jd": "React"}
                supplied = client.post(path + "/commands", json=payload, headers=command)
                self.assertEqual(supplied.status_code, 200, supplied.text)
                self.assertEqual(client.post(path + "/commands", json=payload, headers=command).status_code, 200)
                initial = client.get(path + "/events").text
                self.assertIn("SUGGESTION_READY", initial)
                first = next(line.split(": ", 1)[1] for line in initial.splitlines() if line.startswith("id: "))
                replay = client.get(path + "/events", headers={"Last-Event-ID": first}).text
                self.assertNotIn(f"id: {first}\n", replay)
                self.assertIn("SUGGESTION_READY", replay)
                model.assert_called_once()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    responses = list(pool.map(lambda action: self.action(client, run, action, 0), ["apply", "withdraw"]))
                self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
                if responses[1].status_code == 200:
                    self.assertEqual(client.get(self.doc).json()["version"], 0)
                other = self.create(client, version=client.get(self.doc).json()["version"])
                version = client.get(self.doc).json()["version"]
                self.assertEqual(self.action(client, other, "withdraw", version).status_code, 200)
                self.assertEqual(self.action(client, other, "apply", version).status_code, 409)

    def test_revocation_blocks_late_worker_and_reviews_novel_facts(self):
        entered, release = threading.Event(), threading.Event()
        def slow(*_, **__):
            entered.set()
            release.wait(5)
            return self.candidate()
        with TestClient(app.app) as client:
            self.upload(client)
            with patch("rewrite.rewrite_candidate", return_value=(
                "MODEL_REPLIED", Candidate(text="Vue 70%", evidence=["React"], concerns=[])
            )):
                review = self.create(client)
            self.assertEqual(self.action(client, review, "apply", 0).status_code, 409)
            with patch("rewrite.rewrite_candidate", side_effect=slow), ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(self.create, client)
                self.assertTrue(entered.wait(5))
                try:
                    removed = client.post(f"/api/uploads/{self.source}/commands", json={"action": "remove"}, headers=key())
                    self.assertEqual(removed.status_code, 200)
                finally:
                    release.set()
                run = result.result()
            self.assertEqual(client.get(f"/api/rewrite/session/runs/{run}").json()["status"], "failed")
            with sqlite3.connect(app.DATABASE) as conn:
                self.assertIsNone(conn.execute("SELECT 1 FROM rewrite_suggestions WHERE id=?", (run,)).fetchone())

    def test_review_findings_and_no_change_are_persisted_without_writing(self):
        cases = [
            ("React 40%", ["模型提示核对"], "unchanged", "NO_TEXT_CHANGE", ["MODEL_CONCERNS"]),
            ("40% React", ["模型提示核对"], "needs_review", "UNVERIFIED_FACTS", ["MODEL_CONCERNS"]),
            ("Vue 70%", [], "needs_review", "UNVERIFIED_FACTS", ["UNSUPPORTED_TERMS", "UNSUPPORTED_LINE_QUANTITIES"]),
        ]
        with TestClient(app.app) as client:
            self.upload(client)
            for text, concerns, state, reason, codes in cases:
                with self.subTest(reason=reason, codes=codes), patch("rewrite.rewrite_candidate", return_value=(
                    "MODEL_REPLIED", Candidate(text=text, evidence=["React 40%"], concerns=concerns)
                )), self.assertLogs("uvicorn.error") as audit_log:
                    run = self.create(client)
                    self.assertEqual(client.get(f"/api/rewrite/session/runs/{run}").json()["reason"], reason)
                    message = next(item for item in client.get("/api/chat/session/messages").json() if item["suggestion_id"] == run)
                    self.assertEqual(message["suggestion_state"], state)
                    self.assertEqual([finding["code"] for finding in message["review_findings"]], codes)
                    log = next(line for line in audit_log.output if '"node": "validate_candidate"' in line)
                    self.assertIn(reason, log)
                    for code in codes:
                        self.assertIn(code, log)
                    self.assertNotIn("模型提示核对", log)
                    self.assertNotIn("Vue", log)
                    self.assertEqual(self.action(client, run, "apply", 0).status_code, 409)
            self.assertEqual(client.get(self.doc).json()["version"], 0)

    def test_editable_units_restore_structure_and_reject_duplicate_or_missing_ids(self):
        original = "项目描述：开发页面。\n\n项目业绩：\n1. 完成配置。"
        candidate = Candidate(text="实现页面开发。\n完成配置更新。", evidence=["开发页面。"],
                              concerns=[], unit_ids=["line-1", "line-4"])
        self.assertEqual(assemble_candidate(original, candidate),
                         "项目描述：实现页面开发。\n\n项目业绩：\n1. 完成配置更新。")
        for invalid in (["line-1"], ["line-1", "line-1"], ["line-4", "line-1"]):
            self.assertIsNone(assemble_candidate(original, candidate.model_copy(update={"unit_ids": invalid})))

    def test_free_draft_reorders_and_merges_paragraphs_with_source_evidence(self):
        from rewrite import rewrite_candidate
        original = "开发培训控制台。\n封装 Vue 菜单组件。\n用于培训页面。"
        draft = "培训页面支持使用 Vue 菜单组件，负责该控制台开发。"
        payload = {"text": draft, "evidence": ["开发培训控制台。"], "concerns": [],
                   "paragraph_evidence": [["开发培训控制台。", "封装 Vue 菜单组件。", "用于培训页面。"]]}

        async def model(prompt, source, emit):
            self.assertEqual(source, original)
            self.assertIn("可重组、合并、重排", prompt)
            emit(json.dumps(payload, ensure_ascii=False))

        with patch("chat.stream_model_reply", model):
            reason, candidate = rewrite_candidate(original, "突出成果", None, lambda _: None,
                                                  lambda: True, template=6)
        self.assertEqual(reason, "MODEL_REPLIED")
        self.assertEqual(candidate.text, draft)
        payload["paragraph_evidence"] = [["其他项目。"]]
        with patch("chat.stream_model_reply", model):
            reason, _ = rewrite_candidate(original, "突出成果", None, lambda _: None,
                                          lambda: True, template=6)
        self.assertEqual(reason, "OUTPUT_EVIDENCE_MISMATCH")

    def test_free_draft_flags_kas_technology_disconnected_from_its_use(self):
        from rewrite import free_draft_findings
        original = ("IDE 远程 SSH 容器终端使用 vue-web-terminal、socket.io-client、KubernetesAPI。\n"
                    "基于 ECharts 在训练详情展示 GPU、NAS 和网络监控。\n"
                    "使用 Monaco Editor 编辑 YAML，支持关键字查找。")
        changed = Candidate(
            text="使用 ECharts 开发 IDE 远程 SSH 容器终端。\n"
                 "训练详情提供 GPU、NAS、网络监控，通过 vue-web-terminal、socket.io-client 和 Kubernetes API 实现。\n"
                 "YAML 支持在线编辑，关键字可查找，使用 Monaco Editor。",
            evidence=["基于 ECharts 在训练详情展示 GPU、NAS 和网络监控。"], concerns=[])
        findings = free_draft_findings(original, changed, ["detailed"])
        self.assertIn("CONTRIBUTION_TARGET_MISSED", [finding["code"] for finding in findings])

    def test_recoverable_draft_keeps_grounded_prefix_and_isolates_neighbor_quote(self):
        from rewrite import CandidateTextStreamer, recover_draft
        source = "负责 PostgreSQL 配置和查询。\n负责前端组件开发及接口联调。"
        for raw, error, expected in [
            (json.dumps({"text": "负责 PostgreSQL 配置和查询。\n仅说新增 Docker",
                         "paragraph_evidence": [["负责 PostgreSQL 配置和查询。"]]}, ensure_ascii=False),
             None, "EVIDENCE_MISSING"),
            (json.dumps({"text": "负责 PostgreSQL 配置和查询。\n负责 Docker 开发。",
                         "paragraph_evidence": [["负责 PostgreSQL 配置和查询。"], ["隔壁公司的项目。"]]}, ensure_ascii=False),
             None, "EVIDENCE_OUTSIDE_SELECTION"),
            ('{"text":"负责 PostgreSQL 配置和查询。\\n开始写还未结束', "OUTPUT_SCHEMA_INVALID", "EVIDENCE_RESTORED"),
        ]:
            with self.subTest(error=error, expected=expected):
                stream = CandidateTextStreamer(lambda _: None)
                stream.feed(raw)
                capture = {}
                reason, candidate = recover_draft(source, stream, capture, error)
                self.assertEqual(reason, "MODEL_REPLIED")
                self.assertEqual(candidate.text, source.splitlines()[0])
                self.assertTrue(capture["partial"])
                self.assertIn(expected, [issue["code"] for issue in capture["issues"]])

    def test_diagnostics_are_session_scoped_and_failed_run_can_retry(self):
        async def malformed(_prompt, _original, emit):
            emit('{"text":"未结束')

        with TestClient(app.app) as client, patch("chat.stream_model_reply", malformed):
            self.upload(client)
            run = self.create(client, shortcut_ids=["highlight_results"])
            path = f"/api/rewrite/session/runs/{run}"
            state = client.get(path).json()
            self.assertEqual(state["status"], "failed")
            response = client.get(path + "/diagnostics")
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual([item["generation"] for item in response.json()["attempts"]], [1, 2])
            self.assertEqual(response.json()["attempts"][0]["raw"], '{"text":"未结束')
            self.assertEqual(client.get(path.replace("/session/", "/other/") + "/diagnostics").status_code, 404)
            self.assertEqual(client.post(path + "/commands", headers=key(), json={
                "action": "retry", "generation": 2,
            }).status_code, 200)
            self.assertEqual([item["generation"] for item in client.get(path + "/diagnostics").json()["attempts"]],
                             [1, 2, 3, 4])

    def test_technical_spellings_match_without_permitting_substrings_or_new_facts(self):
        from rewrite import unsupported_terms
        self.assertEqual(unsupported_terms("使用 KubernetesAPI、ECharts、socket.io。",
                                           "使用 Kubernetes API、echarts、Socket-IO。"), [])
        self.assertEqual(unsupported_terms("使用 PostgreSQL 与 KubernetesAPI。",
                                           "使用 SQL、Kubernetes API、Docker 和 30%。"),
                         ["30%", "Docker", "SQL"])

    def test_repeated_role_near_page_bottom_does_not_remove_company_heading(self):
        from rewrite import page_continuations
        from rewrite_sections import group_blocks
        def block(page, index, text, top):
            return {"page": page, "anchor": f"p{page}:{index}", "text": text,
                    "bbox": [24, top, 240, top+12], "page_height": 842}
        blocks = [
            block(1, 1, "工作经历", 600),
            block(1, 2, "甲公司  2023.12-至今", 655),
            block(1, 3, "开发组长", 678),
            block(1, 4, "维护甲公司后台。", 700),
            block(1, 5, "乙公司  2018.05-2023.11", 760),
            block(1, 6, "开发组长", 762),
            block(1, 7, "工作描述：实现前端功能，与后", 815),
            block(2, 1, "端工程师配合。", 18),
            block(2, 2, "开发组长", 760),
        ]
        first, left, right = group_blocks(blocks)
        self.assertNotIn("乙公司", first["text"])
        self.assertEqual(left["logical_id"], right["logical_id"])
        self.assertIn("与后端工程师配合", page_continuations(left, [first, left, right])[0][1])

    def test_candidate_text_streamer_ignores_nested_text_and_accepts_field_reordering(self):
        received = []
        stream = CandidateTextStreamer(received.append)
        for delta in ['{"meta":{"text":"ignored"},', '"evidence":["原文"],"te', 'xt":"新', '正文"}']:
            stream.feed(delta)
        self.assertEqual("".join(received), "新正文")
        self.assertTrue(stream.closed)

    def test_candidate_text_streamer_decodes_split_json_escapes(self):
        received = []
        stream = CandidateTextStreamer(received.append)
        stream.feed('{"text":"第一段\\n第')
        stream.feed('二段 \\"重点\\" \\ud83d')
        self.assertEqual("".join(received), '第一段\n第二段 "重点" ')
        stream.feed('\\ude00","evidence":["原文"]}')
        self.assertEqual("".join(received), '第一段\n第二段 "重点" 😀')
        self.assertTrue(stream.closed)

    def test_pdf_standalone_prose_heading_folds_two_visual_breaks(self):
        raw = "\n".join(["项目描述：", "维护数据后台，", "支持配置，", "并提供查询。", "项目业绩：",
                         *(f"{n}. 维护模块。" for n in range(1, 13))])
        self.assertEqual(len(raw.splitlines()), 17)
        semantic = semantic_pdf_text(raw, standalone_prose=True)
        self.assertEqual(len(semantic.splitlines()), 15)
        self.assertIn("项目描述：\n维护数据后台，支持配置，并提供查询。\n项目业绩：", semantic)
        self.assertTrue(same_structure(semantic, semantic.replace("并提供查询", "支持查询")))
        self.assertFalse(same_structure(semantic, semantic.replace("\n12. 维护模块。", "")))
        independent = "项目描述：\n维护后台。\n支持配置。"
        self.assertEqual(semantic_pdf_text(independent, standalone_prose=True), independent)

    def test_v8_unlabeled_prose_wrap_keeps_role_and_logical_rows(self):
        from rewrite import semantic_pdf_lines, rewrite_source
        role="个人项目 · 主导架构设计与技术方案（前端 + FastAPI 后端 + Electron 桌面端）"
        first="以自然语言生成与修改数据大屏的桌面级应用：AI 生成图表与布局，预览确认后落盘，支持对话式增量修改、版本回滚与离线包"
        second="导出。项目由我主导架构设计与技术方案。"
        original="\n".join([role,first,second,"• 端到端交付：打通四条主链路。"])
        # The role/title must be kept separate even if long.
        units,rows=semantic_pdf_lines(original,standalone_prose=True,fold_unlabeled_prose=True)
        self.assertEqual(units,[role,first+second,"• 端到端交付：打通四条主链路。"])
        self.assertEqual(rows,[[0],[1,2],[3]])
        self.assertEqual(rewrite_source({"text":original},"resume.pdf",8),"\n".join(units))

    def test_v8_labeled_pdf_wrap_with_blank_slot(self):
        from rewrite import semantic_pdf_lines
        original="| 多级权限：针对六类角色，按照组\n\n织层级实现筛选。\n| 微前端：接入子应用，处理路由\n与生命周期。"
        units,rows=semantic_pdf_lines(original,standalone_prose=True,fold_unlabeled_prose=True)
        self.assertEqual(units,["| 多级权限：针对六类角色，按照组织层级实现筛选。","| 微前端：接入子应用，处理路由与生命周期。"])
        self.assertEqual(rows,[[0,2],[3,4]])

    def test_structure_diagnostic_identifies_wrapped_line_and_list_marker(self):
        original = "内容：\n维护前端页面\n并开发组件\n1. 修复缺陷"
        self.assertEqual(structure_mismatch(original, "内容：\n维护页面并开发组件\n1. 修复缺陷")[0], "LINE_COUNT")
        self.assertEqual(structure_mismatch(original, "内容：\n维护页面\n开发组件\n- 修复缺陷")[0], "LIST_MARKER")

    def test_structure_keeps_metadata_and_original_list_markers(self):
        original = "工作内容：\n1. 维护页面\n2. 开发组件\n• 跟进排期"
        self.assertTrue(same_structure(original, "工作内容：\n1. 页面维护\n2. 组件开发\n• 跟进项目排期"))
        self.assertFalse(same_structure(original, "主要成果：\n1. 页面维护\n2. 组件开发\n• 跟进排期"))
        self.assertFalse(same_structure(original, "工作内容：\n- 维护页面\n- 开发组件\n• 跟进排期"))
        self.assertFalse(same_structure(original, "工作内容：\n1. 维护页面\n• 跟进排期"))

    def test_publish_increment_before_model_finishes_and_replay(self):
        published, finish = threading.Event(), threading.Event()

        async def stream_model_reply(_prompt, _original, emit):
            emit('{"text":"40%')
            published.set()
            await asyncio.to_thread(finish.wait, 5)
            emit(' React","evidence":["React 40%"],"unit_ids":["line-1"],"concerns":[]}')

        with TestClient(app.app) as client, patch("chat.stream_model_reply", stream_model_reply):
            self.upload(client)
            with ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(self.create, client)
                try:
                    self.assertTrue(published.wait(5))
                    with sqlite3.connect(app.DATABASE) as conn:
                        event_id, run, raw = conn.execute(
                            "SELECT id,run_id,payload FROM events WHERE json_extract(payload,'$.reason')='MODEL_TOKEN'"
                        ).fetchone()
                    self.assertEqual(json.loads(raw)["delta"], "40%")
                    path = f"/api/rewrite/session/runs/{run}"
                    self.assertEqual(client.get(path).json()["status"], "running")
                    self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").status_code, 404)
                finally:
                    finish.set()
                self.assertEqual(worker.result(), run)
            replay = client.get(path + "/events", headers={"Last-Event-ID": str(event_id)})
            self.assertNotIn('"delta": "40%"', replay.text)
            self.assertIn('"delta": " React"', replay.text)
            self.assertIn("SUGGESTION_READY", replay.text)
            self.assertEqual(self.action(client, run, "apply", 0).status_code, 200)
            self.assertEqual(self.action(client, run, "undo", 1).status_code, 200)

    def test_keyed_eight_units_missing_one_preserves_boundaries(self):
        from rewrite import rewrite_candidate
        original = "\n".join(f"- 原文条目 {i}。" for i in range(1,9))
        payload = {"unit_texts":[{"id":f"line-{i}","text":f"原文条目 {i}。"} for i in range(1,9) if i!=4],
                   "evidence":["line-1"],"concerns":[]}
        async def model(_prompt,_source,emit):
            raw=json.dumps(payload,ensure_ascii=False)
            for i in range(0,len(raw),13):
                emit(raw[i:i+13])
        with patch("chat.stream_model_reply",model):
            capture={}; deltas=[]
            reason,candidate=rewrite_candidate(original,"优化",None,deltas.append,lambda:True,capture=capture)
            self.assertEqual(reason,"MODEL_REPLIED")
            self.assertEqual(capture["missing_units"],["line-4"])
            self.assertEqual(candidate.text,original)
            self.assertEqual(len(deltas),7)
            payload["unit_texts"].append({"id":"line-4","text":"原文条目 4。"})
            capture={}
            reason,candidate=rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture=capture)
            self.assertEqual(reason,"MODEL_REPLIED")
            self.assertNotIn("partial",capture)
            self.assertEqual(candidate.text,original)
            payload["unit_texts"].append({"id":"line-4","text":"重复"})
            reason,_=rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture={})
            self.assertEqual(reason,"OUTPUT_UNIT_MISMATCH")
            payload["unit_texts"][-1]["id"]="line-99"
            reason,_=rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture={})
            self.assertEqual(reason,"OUTPUT_UNIT_MISMATCH")

    def test_keyed_eight_retry_failure_keeps_reviewable_candidate(self):
        lines = ["- 负责页面开发工作。" for _ in range(8)]
        original = "\n".join(lines)
        attempts=[]
        async def model(prompt,source,emit):
            attempts.append(prompt)
            if len(attempts)==2:
                self.assertIn("上一稿缺少以下 ID：line-4",prompt)
                emit('{"text":"broken","unit_ids":[],"evidence":["line-1"],"concerns":[]}')
                return
            units=editable_units(source)
            self.assertEqual(len(units),8)
            emit(json.dumps({"unit_texts":[{"id":uid,"text":"负责开发页面。"} for uid in units if uid!="line-4"],
                             "evidence":["line-1"],"concerns":[]},ensure_ascii=False))
        with TestClient(app.app) as client,patch("chat.stream_model_reply",model):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"更简洁"}
            run=self.create(client)
            state=client.get(f"/api/rewrite/session/runs/{run}").json()
            self.assertEqual(state["reason"],"DRAFT_PARTIAL")
            candidate=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(candidate["state"],"needs_review")
            self.assertEqual(candidate["proposed"].splitlines()[3],lines[3])
            self.assertEqual(len(candidate["proposed"].splitlines()),8)
            self.assertEqual(self.action(client,run,"apply",0).status_code,409)
            self.assertEqual(client.get(self.doc).json()["version"],0)

    def test_evaluated_draft_reorganized_candidate_and_fact_risk(self):
        original = "\n".join(["- 负责 React 页面开发。","- 负责 React 接口联调。"])
        response={"text":"- 负责 React 页面开发和接口联调。","evidence":["负责 React 页面开发。"],"concerns":[]}
        async def model(_prompt,_source,emit):
            emit(json.dumps(response,ensure_ascii=False))
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",return_value={"fact_status":"consistent","goal_status":"met","feedback":[]}):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"更简洁"}
            run=self.create(client)
            result=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(result["state"],"pending")
            self.assertEqual(len(result["proposed"].splitlines()),1)
            reply=next(m for m in client.get("/api/chat/session/messages").json() if m["suggestion_id"]==run)
            self.assertTrue(reply["evaluation"]["semantic_verified"])
            response["text"]="- 独立主导 React 页面开发，提升 90%。"
            risky=self.create(client)
            result=client.get(f"/api/rewrite/session/suggestions/{risky}").json()
            self.assertEqual(result["state"],"needs_review")
            refused=self.action(client,risky,"apply",0)
            self.assertEqual(refused.status_code,409)
            self.assertEqual(refused.json()["detail"],"FACT_CONFIRMATION_REQUIRED")
            self.assertEqual(client.get(self.doc).json()["version"],0)
            self.assertEqual(self.action(client,run,"apply",0).status_code,200)

    def test_direct_rephrase_has_one_generation_and_quality_advisory(self):
        original="- 大屏：将固定尺寸布局重构为随屏适配方案，同一套监控看板在不同分辨率终端完整呈现。"
        copied=original+"实现跨终端完整呈现。"
        calls=[]
        async def model(prompt,source,emit):
            calls.append(prompt)
            emit(json.dumps({"text":copied,"evidence":[source],"concerns":[]},ensure_ascii=False))
        review={"fact_status":"consistent","goal_status":"met","feedback":[]}
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_planning.plan") as plan,patch("rewrite_policy.semantic_review",return_value=review) as reviewer:
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"换个说法","shortcut_ids":["rephrase"]}
            run=self.create(client)
            plan.assert_not_called()
            reviewer.assert_called_once()
            self.assertEqual(len(calls),1)
            self.assertIn("不是突出成果或扩写",calls[0])
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").json()["state"],"pending")
            self.assertEqual(self.action(client,run,"apply",0).status_code,200)

    def test_evaluated_fact_confirmation_is_explicit(self):
        original="- 使用 React 开发页面。"
        async def model(_prompt,source,emit):
            emit(json.dumps({"text":"- 使用 React 开发页面，覆盖 3 家客户。","evidence":["使用 React 开发页面。"],"concerns":[]},ensure_ascii=False))
        review={"fact_status":"uncertain","goal_status":"met","feedback":["客户数量需要确认"]}
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",return_value=review):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"突出成果"}
            run=self.create(client)
            path=f"/api/rewrite/session/suggestions/{run}/commands"
            refused=client.post(path,headers=key(),json={"action":"apply","expected_version":0})
            self.assertEqual(refused.status_code,409)
            self.assertEqual(refused.json()["detail"],"FACT_CONFIRMATION_REQUIRED")
            self.assertEqual(client.get(self.doc).json()["version"],0)
            accepted=client.post(path,headers=key(),json={"action":"apply","expected_version":0,"confirm_facts":True})
            self.assertEqual(accepted.status_code,200,accepted.text)
            self.assertEqual(accepted.json()["version"],1)

    def test_structured_apply_bypasses_pdf_repaint_and_undo_restores_source(self):
        async def model(_prompt,source,emit):
            emit(json.dumps({"text":"- 负责 React 页面及接口联调。","evidence":["负责 React 页面开发。"],"concerns":[]},ensure_ascii=False))
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}),TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",return_value={"fact_status":"consistent","goal_status":"met","feedback":[]}),patch("rewrite.pdf_plan",side_effect=AssertionError("old renderer called")):
            with fitz.open() as pdf:
                p=pdf.new_page()
                for i,line in enumerate(["项目经历","示例项目  2024.01-2024.06","- 负责 React 页面开发。","- 负责 React 接口联调。"]):
                    p.insert_text((40,45+22*i),line,fontname="china-s")
                raw=pdf.tobytes()
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.pdf",raw)},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            before=client.get(self.doc).json()
            section=next(x for x in before["sections"] if "React" in x["text"])
            self.assertIn("<li>",before["structured_html"])
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"更简洁"}
            run=self.create(client)
            # Mocked model only; new version commits structured text, not PDF paint.
            path=f"/api/rewrite/session/suggestions/{run}/commands"
            applied=client.post(path,headers=key(),json={"action":"apply","expected_version":0,"layout_mode":"structured"})
            self.assertEqual(applied.status_code,200,applied.text)
            self.assertEqual(applied.json()["layout_mode"],"structured")
            after=client.get(self.doc).json()
            self.assertEqual(after["layout_mode"],"structured")
            self.assertIn("负责 React 页面及接口联调。",after["structured_html"])
            self.assertNotIn("负责 React 页面开发。",after["structured_html"])
            self.assertEqual(client.get(f"/api/uploads/{source}/pdf").content,raw)
            self.assertEqual(self.action(client,run,"undo",1).status_code,200)
            undone=client.get(self.doc).json()
            self.assertEqual(undone["structured_html"],before["structured_html"])
            self.assertEqual(undone["layout_mode"],"original")

    def test_evaluated_pdf_layout_independent_of_content(self):
        async def model(_prompt,source,emit):
            self.assertIn("React",source)
            emit(json.dumps({"text":"- 负责 React 页面开发和接口联调。","evidence":["负责 React 页面开发。"],"concerns":[]},ensure_ascii=False))
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",return_value={"fact_status":"consistent","goal_status":"met","feedback":[]}):
            with fitz.open() as pdf:
                page=pdf.new_page()
                for i,line in enumerate(["项目经历","示例项目  2024.01-2024.06","项目业绩：","- 负责 React 页面开发。","- 负责 React 接口联调。"]):
                    page.insert_text((40,45+22*i),line,fontname="china-s")
                raw=pdf.tobytes()
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.pdf",raw)},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=next(x for x in client.get(self.doc).json()["sections"] if "React" in x["text"])
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"更简洁"}
            run=self.create(client)
            state=client.get(f"/api/rewrite/session/runs/{run}").json()
            self.assertEqual(state["reason"],"SUGGESTION_READY")
            result=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(result["state"],"pending")
            self.assertEqual(result["proposed"],"- 负责 React 页面开发和接口联调。")
            applied=self.action(client,run,"apply",0)
            self.assertEqual(applied.status_code,200,applied.text)
            self.assertEqual(applied.json()["layout_mode"],"reflow")
            document=client.get(self.doc).json()
            self.assertEqual(document["version"],1)
            self.assertEqual(document["layout_mode"],"reflow")
            self.assertTrue(all(s["native_replacement"] and s["regions"] for s in document["sections"]))
            with fitz.open(stream=client.get(self.doc+"/pdf/1").content,filetype="pdf") as rendered:
                self.assertIn("负责 React 页面开发和接口联调", "".join(p.get_text() for p in rendered))
            self.assertEqual(client.get(f"/api/uploads/{source}/pdf").content,raw)
            self.assertEqual(self.action(client,run,"undo",1).status_code,200)
            self.assertEqual(client.get(self.doc+"/pdf/2").content,raw)

    def test_evaluation_chain_feedback_and_policy(self):
        from rewrite_policy import temperature
        original="- 负责 React 页面开发。\n- 负责 React 接口联调。"
        prompts=[]; temps=[]
        async def model(prompt,source,emit):
            prompts.append(prompt); temps.append(temperature.get())
            text=original if len(prompts)==1 else "- 负责 React 页面开发和接口联调。"
            emit(json.dumps({"text":text,"evidence":["负责 React 页面开发。"],"concerns":[]},ensure_ascii=False))
        reviews=[{"fact_status":"consistent","goal_status":"revise","feedback":["重组句子，减少重复。"]},
                 {"fact_status":"consistent","goal_status":"met","feedback":[]},{"fact_status":"consistent","goal_status":"met","feedback":[]}]
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",side_effect=reviews):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"","shortcut_ids":["highlight_results","quantify","detailed"]}
            run=self.create(client)
            self.assertEqual(temps,[.5,.5])
            self.assertIn("重组句子，减少重复",prompts[1])
            self.assertIn("候选稿",prompts[1])
            self.assertNotIn("previous_draft",prompts[1])
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").json()["state"],"pending")
            self.assertEqual(client.get(f"/api/rewrite/session/runs/{run}").json()["generation"],2)
            child=self.create(client,text="再简洁一点",parent_suggestion=run)
            self.assertEqual(temps[-1],.3)
            self.assertIn("上一轮评价",prompts[-1])
            self.assertIn("previous_draft",prompts[-1])
            self.assertIn("再简洁一点",prompts[-1])
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{child}").json()["state"],"pending")

    def test_direct_concise_retries_longer_candidate_without_planner(self):
        original="- 模块：参与了页面开发工作，并且负责对接口进行联调。"
        longer="- 模块：参与了页面开发工作，并且负责对接口进行联调工作。"
        shorter="- 模块：参与页面开发，负责接口联调。"
        calls=[]
        async def model(prompt,source,emit):
            calls.append(prompt)
            emit(json.dumps({"text":longer if len(calls)==1 else shorter,"evidence":[source],"concerns":[]},ensure_ascii=False))
        review={"fact_status":"consistent","goal_status":"met","feedback":[]}
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_planning.plan") as planner,patch("rewrite_policy.semantic_review",return_value=review):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"","shortcut_ids":["concise"]}
            run=self.create(client)
            planner.assert_not_called()
            self.assertEqual(len(calls),2)
            self.assertIn("本轮只精简",calls[0])
            self.assertNotIn("构建页面级状态管理机制",calls[0])
            self.assertIn("正文未缩短",calls[1])
            suggestion=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(suggestion["proposed"],shorter)
            self.assertEqual(suggestion["state"],"pending")

    def test_model_policy_review_gateway(self):
        from rewrite_policy import semantic_review, settings_for
        self.assertEqual(settings_for(["highlight_results","quantify","detailed"],""),.5)
        self.assertEqual(settings_for(["detailed"],"再简洁一点"),.3)
        with patch("model_service.chat_completion",return_value={"message":{"content":'{"fact_status":"consistent","goal_status":"met","feedback":[]}'}}) as client:
            review=semantic_review("原文","候选","突出成果",["highlight_results"])
            self.assertEqual(review["fact_status"],"consistent")
            self.assertEqual(client.call_args.kwargs["temperature"],.1)
            self.assertTrue(client.call_args.kwargs["json_output"])

    def test_pdf_adaptive_fallback_font(self):
        from pdf_blocks import extract_pdf_blocks
        from rewrite_sections import group_blocks
        from rewrite_pdf import make_plan,render
        with fitz.open() as doc:
            page=doc.new_page()
            page.insert_text((40,50),"负责 React 页面开发工作。",fontname="china-s")
            page.insert_text((40,100),"相邻文字不修改",fontname="china-s")
            raw=doc.tobytes()
            blocks=extract_pdf_blocks(page,1)
        sections=group_blocks(blocks)
        section=sections[0]
        # Simulate a subset font not extractable from source. Retain real source coordinates.
        for block in blocks:
            if "React" in block["text"]:
                for span in block["spans"]: span["font"]="UnavailableSubset"
        target=section["text"].replace("页面开发工作","页面开发")
        plan=make_plan(raw,blocks,section,target,adaptive=True)
        self.assertTrue(plan[0]["font_fallback"])
        with fitz.open(stream=render(raw,[plan]),filetype="pdf") as revised:
            text=revised[0].get_text()
            self.assertIn("页面开发",text)
            self.assertIn("相邻文字不修改",text)

    def test_v8_format_only_and_source_gaps(self):
        from rewrite import normalize_draft_format, unchanged_text, same_structure
        source="• 使用 React 开发页面。\n• 参与接口联调。"
        candidate="  • 使用 React\n开发页面。\n\n  • 参与接口联调。"
        normalized=normalize_draft_format(source,candidate)
        self.assertTrue(unchanged_text(source,normalized))
        self.assertTrue(same_structure(source,normalized))
        from rewrite_policy import semantic_review
        with patch("model_service.chat_completion",return_value={"message":{"content":json.dumps({"fact_status":"consistent","goal_status":"met","feedback":[],"source_gaps":["原文无量化指标","原文未区分个人与团队"]},ensure_ascii=False)}}):
            review=semantic_review(source,normalized,"突出成果",["quantify"])
            self.assertEqual(review["fact_status"],"consistent")
            self.assertEqual(len(review["source_gaps"]),0)
            self.assertEqual(review["goal_status"],"revise")
            self.assertEqual(len(review["unit_reviews"]),2)

    def test_v8_source_gaps_do_not_block_safe_rewrite(self):
        original="- 负责 React 页面开发。\n- 参与接口联调。"
        async def model(_prompt,_source,emit):
            emit(json.dumps({"text":"- 基于 React 负责页面开发，并参与接口联调。","evidence":["负责 React 页面开发。"],"concerns":["原文没有量化指标"]},ensure_ascii=False))
        review={"fact_status":"consistent","goal_status":"met","feedback":[],"source_gaps":["原文没有量化指标"]}
        with patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), TestClient(app.app) as client,patch("chat.stream_model_reply",model),patch("rewrite_policy.semantic_review",return_value=review):
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"突出成果","shortcut_ids":["quantify"]}
            run=self.create(client)
            result=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(result["state"],"pending")
            reply=next(m for m in client.get("/api/chat/session/messages").json() if m["suggestion_id"]==run)
            self.assertEqual(reply["evaluation"]["source_gaps"],["原文没有量化指标"])
            self.assertEqual(self.action(client,run,"apply",0).status_code,200)

    def test_v8_optional_confirmed_fact_scoped_and_inherited(self):
        original = "担任前端开发组长，负责项目研发和团队协作。"
        prompts = []
        async def model(prompt, source, emit):
            prompts.append(prompt)
            text = "担任前端开发组长，承担项目研发与团队协作职责。"
            if "3 人" in prompt:
                text = "担任前端开发组长，带领 3 人团队，承担项目研发与团队协作职责。"
            emit(json.dumps({"text":text,"evidence":[],"concerns":[]},ensure_ascii=False))
        review={"fact_status":"consistent","goal_status":"met","feedback":[],"source_gaps":["实际带领多少人？"]}
        with TestClient(app.app) as client, patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), patch("chat.stream_model_reply",model), patch("rewrite_policy.semantic_review",return_value=review) as reviewer:
            source=client.post("/api/uploads?session_id=session",files={"file":("fixture.md",original.encode())},headers=key()).json()["id"]
            self.doc=f"/api/rewrite/session/sources/{source}"
            section=client.get(self.doc).json()["sections"][0]
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"突出贡献"}
            root=self.create(client)
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{root}").json()["state"],"pending")
            self.assertNotIn("3 人",prompts[-1])
            child=self.create(client,parent_suggestion=root,confirmed_fact="实际带领 3 人团队")
            self.assertIn("3 人",prompts[-1])
            self.assertEqual(reviewer.call_args.kwargs["confirmed_facts"][0]["text"],"实际带领 3 人团队")
            again=self.create(client,parent_suggestion=child,text="继续优化")
            self.assertIn("3 人",prompts[-1])
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{again}").json()["state"],"pending")
            independent=self.create(client)
            self.assertNotIn("3 人",prompts[-1])
            self.assertEqual(self.action(client,again,"apply",0).status_code,200)

    def test_v8_token_budget_every_model_stage_and_required_parent(self):
        from context_engine import budget_messages, rewrite_messages, context_metrics
        from model_service import ModelServiceError
        from rewrite_policy import semantic_review
        metrics={}
        token=context_metrics.set(metrics)
        try:
            with patch.dict(os.environ,{"XINGLV_REWRITE_CONTEXT_TOKENS":"20000","XINGLV_REWRITE_CONTEXT_MARGIN":"100","XINGLV_REWRITE_INPUT_BYTES":"48000"}):
                rewrite_messages("优化","原文")
                self.assertEqual(metrics["output_reserved_tokens"],8192)
                with self.assertRaises(ModelServiceError):
                    rewrite_messages("优化","事实"*4000)
                with patch("model_service.chat_completion",return_value={"message":{"content":'{"fact_status":"consistent","goal_status":"met","feedback":[]}'}}) as gateway:
                    semantic_review("原文","候选","优化",[])
                    self.assertEqual(metrics["stage"],"evaluate")
                    self.assertEqual(metrics["output_reserved_tokens"],8192)
                    with self.assertRaises(ModelServiceError):
                        semantic_review("事实"*5000,"候选","优化",[])
                    self.assertEqual(gateway.call_count,1)
            payload=json.dumps({"instruction":"优化","previous_draft":"旧稿"*1000,"require_previous_draft":True},ensure_ascii=False)
            with patch.dict(os.environ,{"XINGLV_REWRITE_INPUT_BYTES":"1000"}):
                with self.assertRaises(ModelServiceError):
                    rewrite_messages(payload,"原文")
        finally:
            context_metrics.reset(token)

    def test_rewrite_context_budget_full_source_and_optional_parent(self):
        from context_engine import compact_reference, rewrite_messages
        from model_service import ModelServiceError
        source="React 事实资料。"*1200
        prompt="协议：输出JSON。\n"+json.dumps({"instruction":"保留事实","jd":None,"previous_draft":"旧稿"*8000},ensure_ascii=False)
        with patch.dict(os.environ,{"XINGLV_REWRITE_INPUT_BYTES":"40000","XINGLV_MODEL_INPUT_BYTES":"10000"}):
            messages=rewrite_messages(prompt,source)
            self.assertIn(source,messages[0]["content"])
            self.assertNotIn("previous_draft",messages[1]["content"])
            self.assertIn("保留事实",messages[1]["content"])
        with patch.dict(os.environ,{"XINGLV_REWRITE_INPUT_BYTES":"1000"}):
            with self.assertRaises(ModelServiceError): rewrite_messages(prompt,source)
        self.assertEqual(compact_reference("甲\n甲\n乙"),"甲\n乙")

    def test_source_id_evidence_resolves_to_exact_text_and_rejects_unknown(self):
        from rewrite import rewrite_candidate
        original = "- 使用 React 开发页面。\n- 负责接口联调。"
        payload = {"text":"基于 React 完成页面开发。\n完成接口联调。",
                   "unit_ids":["line-1","line-2"],"evidence":["line-1","line-2"],"concerns":[]}
        async def model(prompt, source, emit):
            self.assertIn("evidence 必须使用", prompt)
            emit(json.dumps(payload,ensure_ascii=False))
        with patch("chat.stream_model_reply",model):
            capture = {}
            reason, candidate = rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture=capture)
            self.assertEqual(reason,"MODEL_REPLIED")
            self.assertEqual(candidate.evidence,["使用 React 开发页面。","负责接口联调。"])
            self.assertEqual(candidate.text,"- 基于 React 完成页面开发。\n- 完成接口联调。")
            payload["evidence"] = ["line-99"]
            capture = {}
            reason, _ = rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture=capture)
            self.assertEqual(reason,"OUTPUT_EVIDENCE_MISMATCH")
            self.assertEqual(capture["issues"][0]["quote"],"line-99")
            self.assertIn("line-99",capture["raw"])
            payload["evidence"] = ["其他项目"]
            reason, _ = rewrite_candidate(original,"优化",None,lambda _:None,lambda:True,capture={})
            self.assertEqual(reason,"OUTPUT_EVIDENCE_MISMATCH")

    def test_strict_evidence_failure_diagnostics_and_original_unchanged(self):
        async def model(_prompt,_source,emit):
            emit('{"text":"40% React","unit_ids":["line-1"],"evidence":["invented citation"],"concerns":[]}')
        with TestClient(app.app) as client, patch("chat.stream_model_reply",model):
            self.upload(client)
            run=self.create(client)
            response=client.get(f"/api/rewrite/session/runs/{run}/diagnostics").json()
            self.assertEqual(response["reason"],"OUTPUT_EVIDENCE_MISMATCH")
            self.assertEqual(len(response["attempts"]),2)
            self.assertEqual(response["attempts"][0]["issues"][0]["quote"],"invented citation")
            self.assertEqual(response["attempts"][0]["source"],"React 40%")
            self.assertEqual(client.get(self.doc).json()["version"],0)

    def test_protocol_retry_streams_a_new_generation_and_publishes_once(self):
        responses = iter([
            '{"text":"first attempt","unit_ids":[],"evidence":["React 40%"],"concerns":[]}',
            '{"evidence":["React 40%"],"text":"40% React","unit_ids":["line-1"],"concerns":[]}',
        ])

        async def model(_prompt, _original, emit):
            emit(next(responses))

        with TestClient(app.app) as client, patch("chat.stream_model_reply", model):
            self.upload(client)
            run = self.create(client)
            raw = client.get(f"/api/rewrite/session/runs/{run}/events").text
            events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ")]
            tokens = [(event["generation"], event["delta"]) for event in events if "delta" in event]
            self.assertEqual(tokens, [(1, "first attempt"), (2, "40% React")])
            retry = next(event for event in events if event["reason"] == "MODEL_RETRYING")
            self.assertEqual(retry["previous_reason"], "OUTPUT_UNIT_MISMATCH")
            self.assertEqual(sum(event["reason"] == "SUGGESTION_READY" for event in events), 1)

    def test_cancel_releases_model_after_jd_is_supplied(self):
        started, released = threading.Event(), threading.Event()

        async def stream_model_reply(_prompt, _original, emit):
            emit('{"text":"React')
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                released.set()

        with TestClient(app.app) as client, patch("chat.stream_model_reply", stream_model_reply):
            self.upload(client)
            run = self.create(client, shortcut_ids=["tailor_to_job"])
            path = f"/api/rewrite/session/runs/{run}"
            with ThreadPoolExecutor(max_workers=1) as pool:
                supply = pool.submit(client.post, path + "/commands", headers=key(), json={
                    "action": "supply_jd", "generation": 1, "jd": "React engineer",
                })
                self.assertTrue(started.wait(5))
                cancelled = client.post(path + "/commands", headers=key(), json={"action": "cancel", "generation": 2})
                self.assertEqual(cancelled.status_code, 200)
                self.assertTrue(released.wait(3))
                self.assertEqual(supply.result().status_code, 200)
            self.assertEqual(client.get(path).json()["status"], "cancelled")
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").status_code, 404)

    def test_switch_running_targeted_rewrite_to_general(self):
        targeted, released = threading.Event(), threading.Event()

        async def stream_model_reply(prompt, _original, emit):
            if "React engineer" in prompt:
                targeted.set()
                try:
                    await asyncio.sleep(10)
                finally:
                    released.set()
            else:
                emit('{"text":"40% React","evidence":["React 40%"],"unit_ids":["line-1"],"concerns":[]}')

        with TestClient(app.app) as client, patch("chat.stream_model_reply", stream_model_reply):
            self.upload(client)
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(self.create, client, jd="React engineer", shortcut_ids=["tailor_to_job"])
                self.assertTrue(targeted.wait(5))
                with sqlite3.connect(app.DATABASE) as conn:
                    run = conn.execute("SELECT run_id FROM rewrite_runs").fetchone()[0]
                path = f"/api/rewrite/session/runs/{run}"
                response = client.post(path + "/commands", headers=key(), json={"action": "continue_general", "generation": 1})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(released.wait(3))
                self.assertEqual(first.result(), run)
            state = client.get(path).json()
            self.assertEqual((state["effective_mode"], state["generation"], state["status"]), ("general", 2, "succeeded"))
            self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").json()["proposed"], "40% React")

    def test_groups_personal_advantages_and_projects(self):
        from rewrite_sections import group_blocks
        sample = ["个人优势", "善于交付", "注重质量", "项目经历", "项目：甲", "React 工作台",
                  "跨页结果", "项目：乙", "另一个项目", "教育经历", "某大学"]
        groups = group_blocks([
            {"anchor": str(index), "text": text, "page": 1 if index < 6 else 2, "bbox": [0, 0, 1, 1]}
            for index, text in enumerate(sample)
        ])
        self.assertEqual([group["title"] for group in groups], ["个人优势", "项目：甲（第 1 页）", "项目：甲（第 2 页）", "项目：乙", "教育经历"])
        self.assertEqual(groups[0]["text"], "善于交付\n注重质量")
        self.assertEqual(groups[1]["text"], "React 工作台")
        self.assertEqual(groups[1]["page"], 1)
        self.assertEqual(groups[2]["page"], 2)
        self.assertEqual(groups[2]["parent_id"], groups[1]["logical_id"])
        self.assertEqual(groups[2]["text"], "跨页结果")

    def test_only_selected_project_changes(self):
        source_text = "个人优势\n擅长交付\n项目经历\n项目：甲\n交付 React 40%\n项目：乙\nPython 支持"
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate", return_value=self.candidate()):
            source = client.post("/api/uploads?session_id=session", headers=key(),
                                 files={"file": ("projects.txt", source_text.encode())}).json()["id"]
            path = f"/api/rewrite/session/sources/{source}"
            original = client.get(path).json()["sections"]
            self.assertEqual([item["title"] for item in original], ["个人优势", "项目：甲", "项目：乙"])
            result = client.post("/api/rewrite/session/runs", headers=key(), json={
                "source_id": source, "section_id": original[1]["id"], "version": 0, "text": "更简洁",
            })
            self.assertEqual(result.status_code, 202)
            run = result.json()["run_id"]
            self.assertEqual(self.action(client, run, "apply", 0).status_code, 200)
            edited = client.get(path).json()["sections"]
            self.assertEqual(edited[0], original[0])
            self.assertEqual(edited[2], original[2])
            self.assertEqual(edited[1]["id"], original[1]["id"])
            self.assertEqual(edited[1]["text"], "React 40%")
            self.assertNotEqual(edited[1]["text"], original[1]["text"])

    def test_shortcuts_only_freeze_known_ids_and_history(self):
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate", return_value=self.candidate()) as model:
            self.upload(client)
            path = "/api/rewrite/session/runs"
            for ids, detail in [([], "INSTRUCTION_REQUIRED"), (["unknown"], "UNKNOWN_SHORTCUT")]:
                response = client.post(path, json={**self.request, "text": " ", "shortcut_ids": ids}, headers=key())
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"], detail)
            model.assert_not_called()
            idempotency = key()
            request = {**self.request, "text": "", "shortcut_ids": ["concise", "concise", "highlight_results"]}
            created = client.post(path, json=request, headers=idempotency)
            self.assertEqual(created.status_code, 202)
            run = created.json()["run_id"]
            self.assertEqual(client.post(path, json=request, headers=idempotency).json(), created.json())
            self.assertEqual(client.post(path, json={**request, "shortcut_ids": ["concise"]}, headers=idempotency).status_code, 409)
            self.assertIn("精简表述", model.call_args.args[1])
            self.assertIn("突出原文已有成果", model.call_args.args[1])
            self.assertIn("仅在原文明确交付", model.call_args.args[1])
            self.assertEqual(model.call_count, 2)
            history = client.get("/api/chat/session/messages").json()
            self.assertEqual(history[0]["text"], "")
            self.assertEqual(history[0]["shortcut_ids"], ["concise", "highlight_results"])
            suggestion = client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(suggestion["shortcut_ids"], ["concise", "highlight_results"])
            self.assertEqual(suggestion["instruction"], "")
            with sqlite3.connect(app.DATABASE) as conn:
                self.assertEqual(conn.execute("SELECT prompt_template_version FROM rewrite_runs").fetchone()[0], 7)

    def test_shortcut_jd_waits_and_uses_only_remaining_instruction(self):
        with TestClient(app.app) as client, patch("rewrite.rewrite_candidate", return_value=self.candidate()) as model:
            self.upload(client)
            run = self.create(client, text="", shortcut_ids=["tailor_to_job"])
            path = f"/api/rewrite/session/runs/{run}"
            self.assertEqual(client.get(path).json()["status"], "waiting_input")
            model.assert_not_called()
            response = client.post(path + "/commands", headers=key(), json={
                "action": "supply_jd", "generation": 1, "jd": "React engineer",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(client.get(path).json()["status"], "succeeded")
            self.assertIn("与 JD 对应", model.call_args.args[1])
            self.assertNotIn("精简表述", model.call_args.args[1])
            self.assertEqual(model.call_args.args[2], "React engineer")
            model.assert_called_once()

    def test_runtime_scenario_one_lists_restart_and_apply(self):
        from agent_runtime import rewrite_graph
        self.assertTrue({"prepare", "generate", "validate_publish"} <= set(rewrite_graph().get_graph().nodes))
        with fitz.open() as pdf:
            page = pdf.new_page()
            for index, line in enumerate(["项目经历", "示例项目  2024.01-2024.06", "项目业绩：",
                                          "1. 使用 React 开发前端页面。", "2. 负责接口联调工作。",
                                          "- 使用 CSS 完成页面布局。", "- 维护项目版本。"]):
                page.insert_text((40, 45 + index * 22), line, fontname="china-s")
            original_pdf = pdf.tobytes()

        calls = []
        async def model(prompt, source, emit):
            calls.append(source)
            self.assertIn("unit_texts", prompt)
            revised = source.replace("使用 React 开发前端页面。", "基于 React 开发页面。").replace(
                "负责接口联调工作。", "负责接口联调。").replace("使用 CSS 完成页面布局。", "使用 CSS 实现布局。")
            units = editable_units(source)
            emit(json.dumps({"text":"\n".join(revised.splitlines()[index][len(prefix):].strip()
                                                 for index,prefix in units.values()),
                             "unit_ids":list(units),"evidence":["使用 React 开发前端页面。"],"concerns":[]}, ensure_ascii=False))

        with patch("chat.stream_model_reply", model):
            with TestClient(app.app) as client:
                source = client.post("/api/uploads?session_id=session", files={"file":("resume.pdf",original_pdf)},headers=key()).json()["id"]
                doc = f"/api/rewrite/session/sources/{source}"
                section = next(s for s in client.get(doc).json()["sections"] if "接口联调" in s["text"])
                self.request = {"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,
                                "text":"突出个人贡献，保持列表结构","shortcut_ids":["highlight_results"]}
                run = self.create(client)
                candidate = client.get(f"/api/rewrite/session/suggestions/{run}").json()
                self.assertEqual(candidate["state"],"pending",candidate)
                self.assertTrue(same_structure(calls[0],candidate["proposed"]))
                self.assertEqual(client.get(doc).json()["version"],0)
            with TestClient(app.app) as client:
                self.assertEqual(client.get(f"/api/rewrite/session/suggestions/{run}").json()["proposed"],candidate["proposed"])
                self.assertEqual(len(calls),1)
                command=key()
                applied=self.action(client,run,"apply",0,command)
                self.assertEqual(applied.status_code,200,applied.text)
                self.assertEqual(self.action(client,run,"apply",0,command).json(),applied.json())
                self.assertEqual(applied.json()["version"],1)
                revised_pdf = client.get(doc+"/pdf/1").content
                if evidence_dir := os.getenv("XINGLV_RT_EVIDENCE"):
                    from pathlib import Path
                    folder = Path(evidence_dir)
                    folder.mkdir(parents=True,exist_ok=True)
                    for name, payload in (("scenario-01-original", original_pdf), ("scenario-01-revised", revised_pdf)):
                        with fitz.open(stream=payload,filetype="pdf") as evidence:
                            evidence[0].get_pixmap(matrix=fitz.Matrix(1,1),clip=fitz.Rect(20,25,560,215)).save(folder / (name+".png"))
                with fitz.open(stream=revised_pdf,filetype="pdf") as rendered:
                    body=rendered[0].get_text()
                    for line in ("1. 基于 React 开发页面。","2. 负责接口联调。","- 使用 CSS 实现布局。","- 维护项目版本。"):
                        self.assertIn(line,body)
                self.assertEqual(self.action(client,run,"undo",1).json()["version"],2)
                self.assertEqual(client.get(doc+"/pdf/2").content,original_pdf)
                self.assertEqual(len(calls),1)
        print("RT-SCENE-01 PASS: ordered/unordered structure, persisted candidate, restart, replay apply, PDF and undo; controlled model")

    def test_runtime_list_contract_rejects_missing_marker_or_indent(self):
        original = "1. 第一项\n  - 第二项\n2. 第三项"
        candidate = Candidate(text="第一项改写\n第二项改写\n第三项改写", evidence=["第一项"], concerns=[],
                              unit_ids=list(editable_units(original)))
        self.assertEqual(assemble_candidate(original,candidate),"1. 第一项改写\n  - 第二项改写\n2. 第三项改写")
        self.assertFalse(same_structure(original,"1. 第一项\n- 第二项\n2. 第三项"))
        self.assertFalse(same_structure(original,"1. 第一项\n  - 第二项\n3. 第三项"))
        self.assertFalse(same_structure(original,"1. 第一项\n2. 第三项"))
        self.assertIsNone(assemble_candidate(original,candidate.model_copy(update={"text":"第一项\n- 第二项\n第三项"})))

    def test_undated_project_and_vector_bullets_keep_page_three_separate(self):
        from pdf_blocks import extract_pdf_blocks
        from rewrite_sections import group_blocks, build_business_chunks
        with fitz.open() as pdf:
            a=pdf.new_page()
            a.insert_text((30,40),"项目经历",fontname="china-s")
            a.insert_text((30,68),"示例分析项目  2025-01 - 2025-06",fontname="china-s")
            a.insert_text((50,100),"分析数据",fontname="china-s")
            a.draw_circle((36,97),2,color=None,fill=(0,0,0))
            a.insert_text((50,122),"生成报告",fontname="china-s")
            a.draw_circle((36,119),2,color=None,fill=(0,0,0))
            b=pdf.new_page()
            for x,y,text in [(50,40,"查询统计"),(50,62,"导出报表"),(30,92,"示例运维平台"),(30,114,"示例公司 · 前端开发工程师"),(50,142,"维护平台"),(50,164,"接入接口"),(30,195,"其他项目  2019"),(30,218,"维护页面")]:
                b.insert_text((x,y),text,fontname="china-s")
                if x==50:b.draw_circle((36,y-3),2,color=None,fill=(0,0,0))
            blocks=[block for i,page in enumerate(pdf,1) for block in extract_pdf_blocks(page,i)]
        sections=group_blocks(blocks)
        analysis=[s for s in sections if "示例分析项目" in s["title"]]
        other=next(s for s in sections if s["title"]=="示例运维平台")
        self.assertEqual([s["page"] for s in analysis],[1,2])
        self.assertTrue(all("维护平台" not in s["text"] for s in analysis))
        self.assertEqual(other["page"],2)
        self.assertTrue("• 维护平台" in other["text"] and "• 接入接口" in other["text"],other)
        self.assertNotIn("维护页面",other["text"])
        chunks=build_business_chunks(sections)
        self.assertEqual(len(next(c for c in chunks if "示例分析项目" in c["title"])["segments"]),2)
        self.assertNotEqual(other["logical_id"],analysis[1]["logical_id"])

    def test_vector_bullet_rewrite_preserves_drawings_without_duplicate_glyph(self):
        with fitz.open() as pdf:
            page=pdf.new_page()
            page.insert_text((30,40),"项目经历",fontname="china-s")
            page.insert_text((30,65),"示例项目  2024.01-2024.06",fontname="china-s")
            for y,text in [(96,"负责开发平台页面。"),(120,"负责维护平台版本。")]:
                page.insert_text((50,y),text,fontname="china-s")
                page.draw_circle((36,y-3),2,color=None,fill=(0,0,0))
            raw=pdf.tobytes()
        async def model(prompt,source,emit):
            self.assertIn("• 负责开发平台页面。",source)
            units=editable_units(source)
            emit(json.dumps({"text":"开发平台页面。\n维护平台版本。","unit_ids":list(units),
                             "evidence":["负责开发平台页面。"],"concerns":[]},ensure_ascii=False))
        with TestClient(app.app) as client, patch("chat.stream_model_reply",model):
            source=client.post("/api/uploads?session_id=session",files={"file":("resume.pdf",raw)},headers=key()).json()["id"]
            doc=f"/api/rewrite/session/sources/{source}"
            section=next(s for s in client.get(doc).json()["sections"] if "开发平台页面" in s["text"])
            self.request={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"精简"}
            run=self.create(client)
            suggestion=client.get(f"/api/rewrite/session/suggestions/{run}").json()
            self.assertEqual(suggestion["state"],"pending",suggestion)
            self.assertEqual(self.action(client,run,"apply",0).status_code,200)
            with fitz.open(stream=client.get(doc+"/pdf/1").content,filetype="pdf") as result:
                self.assertEqual(len(result[0].get_drawings()),2)
                self.assertNotIn("•",result[0].get_text())
                self.assertIn("开发平台页面。",result[0].get_text())
            self.assertEqual(self.action(client,run,"undo",1).status_code,200)
            self.assertEqual(client.get(doc+"/pdf/2").content,raw)

    def test_education_resume_document_endpoint_does_not_500(self):
        with TestClient(app.app) as client:
            with fitz.open() as pdf:
                page = pdf.new_page()
                # Use a CJK-capable PDF font so the fixture contains real Chinese
                # text rather than Helvetica's unsupported-glyph placeholders.
                page.insert_text((40, 50), "教育经历", fontname="china-s")
                page.insert_text((40, 80), "北京理工大学 本科 计算机科学与技术 2018-2022", fontname="china-s")
                page.insert_text((40, 110), "上海交通大学 硕士 软件工程 2022-2025", fontname="china-s")
                original = pdf.tobytes()
            uploaded = client.post(
                "/api/uploads?session_id=education-regression",
                files={"file": ("education.pdf", original)},
                headers=key(),
            )
            self.assertEqual(uploaded.status_code, 200, uploaded.text)
            source_id = uploaded.json()["id"]
            response = client.get(f"/api/rewrite/education-regression/sources/{source_id}")
            self.assertEqual(response.status_code, 200, response.text)
            chunks = response.json()["chunks"]
            education = [chunk for chunk in chunks if chunk["section"] == "学历经历"]
            self.assertEqual(len(education), 2)
            self.assertIn("北京理工大学", education[0]["content"])
            self.assertIn("上海交通大学", education[1]["content"])

