"""Start two real server processes and verify SSE replay and persistent PDF bytes."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager

import fitz
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from account_fixtures import authenticate

URL = "http://127.0.0.1:18080"


@contextmanager
def server(database):
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "18080"],
        cwd=Path(__file__).resolve().parents[1], env={**os.environ, "XINGLV_DB": database},
    )
    try:
        for _ in range(50):
            try:
                httpx.get(URL + "/openapi.json", timeout=0.5, trust_env=False).raise_for_status()
                break
            except httpx.ConnectError:
                if process.poll() is not None:
                    raise RuntimeError("Server exited early")
                time.sleep(0.1)
        else:
            raise RuntimeError("Server startup timed out")
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def event(client, url, cursor):
    with client.stream("GET", url, headers={"Last-Event-ID": str(cursor)}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("id: "):
                event_id = int(line[4:])
            elif line.startswith("data: "):
                return event_id, json.loads(line[6:])
    raise RuntimeError("SSE ended before next event")


with tempfile.TemporaryDirectory() as temp, httpx.Client(base_url=URL, timeout=10, trust_env=False) as client:
    database = str(Path(temp) / "smoke.sqlite3")
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 50), "Xinglv HTTP smoke test")
        fixture = doc.tobytes()
    with server(database):
        authenticate(client, database)
        created = client.post("/api/uploads?session_id=smoke", files={"file": ("smoke.pdf", fixture)},
                              headers={"Idempotency-Key": str(uuid.uuid4())}).raise_for_status().json()
        url = f"/api/uploads/{created['id']}"
        first, running = event(client, url + "/events", 0)
        assert running["status"] == "running"
    with server(database):
        cursor = first
        progress = []
        for _ in range(25):
            next_id, ready = event(client, url + "/events", cursor)
            assert next_id > cursor, "Each replay event must advance the cursor"
            cursor = next_id
            if ready["status"] == "ready":
                break
            assert ready["status"] == "running" and ready["progress"]["stage"] == "parse_pages", ready
            progress.append(ready["progress"]["completed"])
        else:
            raise AssertionError("Upload replay did not reach ready")
        assert progress == sorted(set(progress)) and progress[-1:] == [1], progress
        second = cursor
        pdf = client.get(url + "/pdf").raise_for_status().content
        assert pdf == fixture, "A valid PDF preview must serve the original uploaded bytes"
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            assert doc.page_count == 1 and "HTTP smoke" in doc[0].get_text()
    with sqlite3.connect(database) as conn:
        node = conn.execute("SELECT input_ref,elapsed_ms,reason,status FROM nodes").fetchone()
    print(json.dumps({"trace_id": ready["trace_id"], "node": node, "event_ids": [first, second],
                      "pdf_sha256": hashlib.sha256(pdf).hexdigest()}))
