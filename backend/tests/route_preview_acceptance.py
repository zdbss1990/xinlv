"""Real Semantic Router evaluation isolated from the chat execution path."""
import importlib.util
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance_api import router

if importlib.util.find_spec("semantic_router") is None:
    print("未验证：请安装 backend/requirements-routing.txt。")
    raise SystemExit(77)

app = FastAPI()
app.include_router(router)
path = "/api/_acceptance/route-preview"
headers = {"Origin": "http://testserver", "X-Xinglv-Request": "1"}
cases = [
    ("resume_optimize", "坐地铁到这家公司多久？", "suggest_switch", "job_search"),
    ("job_search", "去这个岗位坐地铁多久？", "continue", None),
    ("job_search", "我今天吃啥了？", "offer_free_chat", "free_chat"),
    ("resume_optimize", "你多大了？", "offer_free_chat", "free_chat"),
    ("job_search", "帮我看看", "clarify", None),
    ("free_chat", "从我家坐地铁去这家公司要多久？", "suggest_switch", "job_search"),
    ("free_chat", "面试时怎么介绍我的项目？", "suggest_switch", "interview_prep"),
    ("free_chat", "我会唱歌", "clarify", None),
]
with TestClient(app, client=("127.0.0.1", 51000), headers=headers) as client:
    for tag, text, decision, suggested in cases:
        reply = client.post(path, json={"tag_id": tag, "text": text})
        assert reply.status_code == 200, reply.text
        hit = reply.json()
        assert (hit["first_hop"], hit["decision"], hit["suggested_tag"]) == (tag, decision, suggested), hit
        assert not hit["generation_called"] and not hit["chat_saved"]
        print(text, "→", hit)
    assert client.post(path, json={"tag_id": "commute_check", "text": "test"}).status_code == 422
    assert client.post(path, json={"tag_id": "unknown", "text": "test"}).status_code == 422
    assert client.post(path, json={"tag_id": "free_chat", "text": "test"},
                       headers={"Origin": "https://unrelated.test"}).status_code == 403
with TestClient(app, client=("192.0.2.1", 51000), headers=headers) as outside:
    assert outside.post(path, json={"tag_id": "free_chat", "text": "test"}).status_code == 404
print(f"PASS: {len(cases)} routing cases, origin check, loopback isolation; no chat generation")
