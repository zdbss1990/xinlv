import os
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx

os.chdir(Path(__file__).resolve().parents[1])
sys.path.insert(0, os.getcwd())
from account_fixtures import authenticate

url = "http://127.0.0.1:18119"
def key():
    return {"Idempotency-Key": str(uuid.uuid4())}

@contextmanager
def server(path):
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "18119"],
                            env={**os.environ, "XINGLV_DB": str(path), "XINGLV_MODEL_BASE_URL": "http://127.0.0.1:18117",
                                 "XINGLV_MODEL_NAME": "controlled-rewrite"})
    try:
        for _ in range(100):
            try:
                httpx.get(url + "/openapi.json", timeout=.3).raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(.1)
        else:
            raise RuntimeError("Server did not start")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)

with tempfile.TemporaryDirectory() as tmp, httpx.Client(base_url=url, timeout=10) as client:
    path = Path(tmp) / "restart.sqlite"
    with server(path):
        authenticate(client, str(path))
        source = client.post("/api/uploads?session_id=restart", headers=key(),
                             files={"file": ("resume.txt", b"React original")}).raise_for_status().json()["id"]
        for _ in range(50):
            response = client.get(f"/api/rewrite/restart/sources/{source}")
            if response.status_code == 200:
                section = response.json()["sections"][0]
                break
            time.sleep(.1)
        else:
            raise AssertionError("Upload did not become ready")
        result = client.post("/api/rewrite/restart/runs", headers=key(), json={
            "source_id": source, "section_id": section["id"], "confirmed": True,
            "version": 0, "text": "请结合 JD 精简",
        }).raise_for_status().json()
        run = result["run_id"]
        run_url = f"/api/rewrite/restart/runs/{run}"
        for _ in range(50):
            if client.get(run_url).json()["status"] == "waiting_input":
                break
            time.sleep(.1)
        else:
            raise AssertionError("Not waiting")
    with server(path):
        before = client.get(run_url).raise_for_status().json()
        assert before["status"] == "waiting_input"
        client.post(run_url + "/commands", headers=key(), json={
            "action": "supply_jd", "generation": before["generation"], "jd": "React developer",
        }).raise_for_status()
        for _ in range(100):
            state = client.get(run_url).json()
            if state["status"] == "succeeded":
                break
            time.sleep(.1)
        else:
            raise AssertionError(state)
        assert "SUGGESTION_READY" in client.get(run_url + "/events").raise_for_status().text
        print(f"PASS process restart, same run={run}, trace={result['trace_id']}, generation={state['generation']}")
