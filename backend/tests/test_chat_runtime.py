import asyncio
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from account_fixtures import TestClient

import app
from resumes import write_version


def key():
    return {"Idempotency-Key": str(uuid.uuid4())}


def wait_until(check):
    for _ in range(160):
        result = check()
        if result:
            return result
        time.sleep(.025)
    raise AssertionError("runtime did not reach expected state")


class ChatRuntimeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(app, "DATABASE", str(Path(temp.name) / "runtime.sqlite")))

    def submit(self, client, body=None, session="chat", headers=None):
        res = client.post(f"/api/chat/{session}/messages?stream=true",
                          headers=headers or key(), json=body or {"text": "hello"})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["run_id"]

    def command(self, client, run, action, generation=1, headers=None):
        return client.post(f"/api/chat/chat/runs/{run}/commands", headers=headers or key(),
                           json={"action": action, "generation": generation})

    def states(self, run):
        with app.db() as conn:
            records = conn.execute("SELECT id,payload FROM events WHERE run_id=? ORDER BY id", (run,)).fetchall()
        return [(row["id"], json.loads(row["payload"])) for row in records]

    def state(self, run, status):
        events = self.states(run)
        return events[-1][1] if events[-1][1]["status"] == status else None

    def has_delta(self, run):
        return any("delta" in data for _, data in self.states(run))

    def test_dual_pointer_prefers_selected_mode_when_alternative_is_weak_or_close(self):
        from workspace_route_preview import decide_scores

        def decision(current, other, third):
            scores = [{"tag": "job_search", "score": current},
                      {"tag": "resume_optimize", "score": other},
                      {"tag": "interview_prep", "score": third}]
            return decide_scores("job_search", scores)

        self.assertEqual(decision(.45, .48, .1)["decision"], "continue")
        self.assertEqual(decision(.40, .62, .1)["suggested_tag"], "resume_optimize")
        self.assertEqual(decision(.40, .61, .58)["decision"], "continue")
        self.assertEqual(decision(.10, .25, .12)["decision"], "clarify")
        result = decision(.19, .62, .59)
        self.assertEqual(result["decision"], "clarify")
        self.assertEqual(result["score_gap"], .43)
        self.assertEqual(result["current_tag_score"], .19)
        self.assertEqual(len(result["candidates"]), 3)

    def test_workspace_first_hop_and_decisions(self):
        with patch("chat_runtime.stream_chat_completion") as model, TestClient(app.app) as client:
            request = {"tag_id": "job_search", "text": "去这个岗位坐地铁多久？",
                       "conditions": {"city": "张家口", "origin": "A", "travel_mode": "transit", "commute_max_minutes": 0}}
            headers = key()
            run = self.submit(client, request, headers=headers)
            with patch("chat_runtime.score_route") as scorer:
                self.assertEqual(self.submit(client, request, headers=headers), run)
                self.assertEqual(client.post("/api/chat/chat/messages?stream=true", headers=headers,
                                             json={**request, "text": "another"}).status_code, 409)
                scorer.assert_not_called()
            with app.db() as conn:
                refs = json.loads(conn.execute("SELECT input_ref FROM nodes WHERE run_id=?", (run,)).fetchone()[0])
                self.assertEqual(refs["tag_id"], "job_search")
                self.assertEqual(refs["conditions"], request["conditions"])
                self.assertNotIn("task_context", refs)
            for body in ({**request, "tag_id": "unknown"}, {**request, "conditions": {"destination": "B"}},
                         {**request, "conditions": {"commute_max_minutes": 301}}):
                self.assertEqual(client.post("/api/chat/chat/messages?stream=true", headers=key(), json=body).status_code, 422)
            self.assertEqual(self.state(run, "failed")["reason"], "CONNECTOR_UNAVAILABLE")
            switch = self.submit(client, {"tag_id": "resume_optimize", "text": "坐地铁到这家公司多久？"})
            self.assertEqual(self.state(switch, "needs_input")["action"]["target_tag"], "job_search")
            path = f"/api/chat/chat/runs/{switch}/decision"
            self.assertEqual(client.post(path.replace("/chat/chat/", "/chat/other/"), json={"action": "switch"}).status_code, 404)
            accepted = client.post(path, json={"action": "switch"})
            self.assertEqual(accepted.status_code, 200, accepted.text)
            self.assertEqual(client.post(path, json={"action": "switch"}).json(), accepted.json())
            self.assertEqual(client.post(path, json={"action": "dismiss"}).status_code, 409)
            history = client.get("/api/chat/chat/messages").json()
            self.assertIsNone(next(item for item in history if item["id"] == switch)["chat_action"])
            off_topic = self.submit(client, {"tag_id": "job_search", "text": "我今天吃啥了？"})
            self.assertEqual(self.state(off_topic, "needs_input")["action"]["target_tag"], "free_chat")
            self.submit(client, request)
            self.assertEqual(client.post(f"/api/chat/chat/runs/{off_topic}/decision", json={"action": "switch"}).status_code, 409)
            model.assert_not_called()

    def test_workspace_age_question_offers_free_chat(self):
        with patch("chat_runtime.stream_chat_completion") as model, TestClient(app.app) as client:
            for tag in ("resume_optimize", "job_search", "interview_prep"):
                with self.subTest(tag=tag):
                    run = self.submit(client, {"tag_id": tag, "text": "你多大了？"})
                    action = self.state(run, "needs_input")["action"]
                    self.assertEqual(action["decision"], "offer_free_chat")
                    self.assertEqual(action["target_tag"], "free_chat")
                    messages = client.get("/api/chat/chat/messages").json()
                    self.assertEqual(next(m for m in messages if m["id"] == run)["chat_action"], action)
            model.assert_not_called()

    def test_router_uses_scores_and_leaves_ambiguous_requests_unstarted(self):
        from workspace_route_preview import score_route

        outcome = score_route("resume_optimize", "面试时怎么介绍我的项目？")
        self.assertEqual(outcome["suggested_tag"], "interview_prep")
        self.assertIsNotNone(outcome["current_tag_score"])
        with patch("chat_runtime.stream_chat_completion") as model, TestClient(app.app) as client:
            run = self.submit(client, {"tag_id": "job_search", "text": "有用吗"})
            action = self.state(run, "needs_input")["action"]
            self.assertEqual(action["button_label"], "补充需求")
            self.assertNotIn("地址", action["description"])
            model.assert_not_called()

    def test_workspace_filter_contract(self):
        with patch("chat_runtime.stream_chat_completion") as model, TestClient(app.app) as client:
            request = {"tag_id": "job_search", "text": "按已选条件筛选岗位",
                       "conditions": {"city": "北京", "job_title": "前端", "salary_min_k": 20, "salary_max_k": 30, "company_size": "100–499人"}}
            run = self.submit(client, request)
            self.assertEqual(self.state(run, "failed")["reason"], "CONNECTOR_UNAVAILABLE")
            self.assertEqual(client.post("/api/chat/chat/messages?stream=true", headers=key(),
                                         json={**request, "conditions": {"salary_min_k": 40, "salary_max_k": 10}}).status_code, 422)
            self.assertEqual(client.post("/api/chat/chat/messages?stream=true", headers=key(),
                                         json={**request, "conditions": {"origin": "地点"}}).status_code, 422)
            for body in ({**request, "tag_id": "commute_check"}, {**request, "conditions": {"origin":"A","destination":"B","travel_mode":"driving","commute_max_minutes":0}}):
                self.assertEqual(client.post("/api/chat/chat/messages?stream=true", headers=key(), json=body).status_code, 422)
            filtered = self.submit(client, {**request, "conditions": {"origin":"A","travel_mode":"driving","commute_max_minutes":0}})
            self.assertEqual(self.state(filtered,"failed")["reason"],"CONNECTOR_UNAVAILABLE")
            model.assert_not_called()

    def test_retired_run_and_action_preserve_history(self):
        from chat_runtime import recover
        with TestClient(app.app) as client:
            run = self.submit(client, {"tag_id":"job_search","text":"按已选条件筛选岗位"})
            switch = self.submit(client, {"tag_id":"resume_optimize","text":"坐地铁到这家公司多久？"})
            with app.db() as conn:
                conn.execute("UPDATE runs SET name='commute_check',status='paused' WHERE id=?", (run,))
                conn.execute("UPDATE events SET payload=json_set(payload,'$.action.target_tag','commute_check') WHERE run_id=? AND json_extract(payload,'$.action.target_tag') IS NOT NULL", (switch,))
                recover(conn)
            self.assertEqual(self.state(run,"cancelled")["reason"],"WORKSPACE_TAG_RETIRED")
            self.assertEqual(client.post(f"/api/chat/chat/runs/{switch}/decision",json={"action":"switch"}).status_code,409)
            history = client.get("/api/chat/chat/messages").json()
            self.assertIsNone(next(m for m in history if m["id"]==switch)["chat_action"])
            self.assertTrue(any(m["id"]==run for m in history))

    def test_commute_provider_tool_without_model(self):
        from map_places import commute_result
        with patch("map_places.provider", return_value={"routes":[{"duration":1200,"distance":8500,"steps":[{"path":"116.4,39.9;116.5,40.0"}]}]}) as provider:
            reply, result = commute_result({"origin":"A","destination":"B","origin_point":{"lat":39.9,"lng":116.4},"destination_point":{"lat":40,"lng":116.5},"travel_mode":"driving","commute_max_minutes":30})
            self.assertEqual(result["minutes"], 20)
            self.assertTrue(result["within_limit"])
            self.assertEqual(len(result["lines"]), 1)
            provider.assert_called_once()
    def test_stream_replay_and_database_reply(self):
        release = False
        calls = []

        async def model(_messages, delta, **options):
            calls.append(options)
            delta("first ")
            while not release:
                await asyncio.sleep(.015)
            delta("last")

        with patch("chat_runtime.stream_chat_completion", model), TestClient(app.app) as client:
            request_key = key()
            run = self.submit(client, headers=request_key)
            self.assertEqual(self.submit(client, headers=request_key), run)
            wait_until(lambda: self.has_delta(run))
            cursor = next(event for event, data in self.states(run) if "delta" in data)
            self.assertEqual(len(client.get("/api/chat/chat/messages").json()), 1)
            release = True
            wait_until(lambda: self.state(run, "succeeded"))
            path = f"/api/chat/chat/runs/{run}/events"
            replay = client.get(path, headers={"Last-Event-ID": str(cursor)}).text
            self.assertNotIn('first ', replay)
            self.assertIn('"delta": "last"', replay)
            self.assertEqual(client.get("/api/chat/chat/messages").json()[-1]["text"], "first last")
            self.assertEqual(client.get(path.replace("/chat/chat/", "/chat/other/")).status_code, 404)
            self.assertEqual(calls, [{"max_tokens": 512, "json_output": False}])

    def test_stop_fences_late_model_output_and_is_idempotent(self):
        cancelled = []

        async def model(_messages, delta, **_):
            delta("partial")
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.append(True)
                delta("late")

        with patch("chat_runtime.stream_chat_completion", model), TestClient(app.app) as client:
            run = self.submit(client)
            wait_until(lambda: self.has_delta(run))
            request_key = key()
            stopped = self.command(client, run, "stop", headers=request_key)
            self.assertEqual(stopped.status_code, 200)
            self.assertEqual(self.command(client, run, "stop", headers=request_key).json(), stopped.json())
            wait_until(lambda: cancelled)
            self.assertEqual(self.states(run)[-1][1]["reason"], "USER_STOPPED")
            self.assertNotIn("late", str(self.states(run)))
            self.assertEqual(client.get("/api/chat/chat/messages").json()[-1]["text"], "partial")

    def test_pause_resume_and_restart_lose_only_model_stream_position(self):
        calls = []

        async def model(messages, delta, **_):
            calls.append(messages)
            delta(str(len(calls)))
            if len(calls) < 3:
                await asyncio.sleep(30)

        with patch("chat_runtime.stream_chat_completion", model):
            with TestClient(app.app) as client:
                run = self.submit(client)
                wait_until(lambda: len(calls) == 1)
                self.assertEqual(self.command(client, run, "pause").status_code, 200)
                self.assertEqual(self.command(client, run, "resume").status_code, 200)
                wait_until(lambda: len(calls) == 2)
            with TestClient(app.app) as client:
                self.assertEqual(wait_until(lambda: self.state(run, "paused"))["reason"], "WORKER_RESTART")
                self.assertEqual(self.command(client, run, "resume", generation=2).status_code, 200)
                wait_until(lambda: self.state(run, "succeeded"))
                self.assertEqual(client.get("/api/chat/chat/messages").json()[-1]["text"], "3")
                self.assertEqual(calls[0], calls[2])
                self.assertEqual(self.states(run)[-1][1]["generation"], 3)

    def test_waiting_attachment_resolves_once_and_pins_formal_version(self):
        calls = []
        release = False

        async def model(messages, delta, **_):
            calls.append(messages[0]["content"])
            if "formal v1" in calls[-1]:
                while not release:
                    await asyncio.sleep(.015)
            delta("reply")

        with patch("chat_runtime.stream_chat_completion", model), TestClient(app.app) as client:
            upload = client.post("/api/uploads?session_id=chat", headers=key(), files={"file": ("resume.txt", b"original facts")})
            source = upload.json()["id"]
            with app.db() as conn:
                conn.execute("UPDATE runs SET status='running' WHERE id=?", (source,))
            payload = {"text": "这里写了什么", "attachment": source, "anchors": ["line:1"]}
            run = self.submit(client, payload)
            self.assertIsNotNone(self.state(run, "waiting_input"))
            with app.db() as conn:
                conn.execute("UPDATE runs SET status='ready' WHERE id=?", (source,))
            wait_until(lambda: self.state(run, "succeeded"))
            self.assertEqual(len(calls), 1)
            self.assertIn("original facts", calls[0])
            with app.db() as conn:
                write_version(conn, "resume", 0, "sample", "formal v1", exists=False, owner_user_id="fixture-user")
                conn.execute("INSERT INTO rewrite_documents VALUES(?,?)", (source, "resume"))
            first = self.submit(client, {**payload, "anchors": []})
            wait_until(lambda: len(calls) == 2)
            with app.db() as conn:
                write_version(conn, "resume", 1, "sample", "formal v2", exists=True, owner_user_id="fixture-user")
            self.assertEqual(self.command(client, first, "pause").status_code, 200)
            self.assertEqual(self.command(client, first, "resume").status_code, 200)
            wait_until(lambda: len(calls) == 3)
            self.assertIn("formal v1", calls[-1])
            release = True
            wait_until(lambda: self.state(first, "succeeded"))
            next_run = self.submit(client, {**payload, "anchors": []})
            wait_until(lambda: self.state(next_run, "succeeded"))
            self.assertIn("formal v2", calls[-1])
            for state in ("failed", "ready"):
                with app.db() as conn:
                    conn.execute("UPDATE runs SET status=?,removed=? WHERE id=?", (state, int(state == "ready"), source))
                denied = self.submit(client, payload)
                self.assertEqual(self.states(denied)[-1][1]["reason"], "ATTACHMENT_UNAVAILABLE")
            cross = self.submit(client, payload, session="other")
            self.assertEqual(self.states(cross)[-1][1]["reason"], "ATTACHMENT_UNAVAILABLE")
