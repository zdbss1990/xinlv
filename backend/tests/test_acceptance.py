import os
import subprocess
import sys
import threading
import unittest
from dataclasses import replace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import acceptance_api
from acceptance_catalog import CASES, execute

HEADERS = {"Origin": "http://testserver", "X-Xinglv-Request": "1"}


class AcceptanceTest(unittest.TestCase):
    def test_local_runner_unknown_target_and_stale_result(self):
        app = FastAPI()
        app.include_router(acceptance_api.router)
        finished = threading.Event()
        release = threading.Event()
        original = acceptance_api.process

        def controlled(run, target, cases):
            if not release.wait(5):
                raise AssertionError("test runner not released")
            try:
                original(run, target, cases)
            finally:
                finished.set()

        version = "before"

        def fingerprints(cases):
            return {case.id: version for case in cases}

        results = {"status": "failed", "actual": "exit 1", "log": "AssertionError: expected 404, got 200"}
        with patch.object(acceptance_api, "runs", {}), patch.object(acceptance_api, "latest", {}), \
             patch.object(acceptance_api, "active", None), patch.object(acceptance_api, "process", controlled), \
             patch.object(acceptance_api, "fingerprints", fingerprints), patch.object(acceptance_api, "execute", return_value=results):
            with TestClient(app, client=("127.0.0.1", 50000), headers=HEADERS) as client:
                self.assertEqual(client.post("/api/_acceptance/runs", json={"target": "npm run other"}).status_code, 404)
                self.assertEqual(client.post("/api/_acceptance/runs", json={"target": "OWN-PDF"}, headers={"Origin": "https://invalid.test"}).status_code, 403)
                response = client.post("/api/_acceptance/runs", json={"target": "OWN-PDF"})
                self.assertEqual(response.status_code, 202, response.text)
                self.assertEqual(client.get("/api/_acceptance").json()["running"]["OWN-PDF"]["status"], "queued")
                self.assertEqual(client.post("/api/_acceptance/runs", json={"target": "OWN-PDF"}).status_code, 409)
                release.set()
                self.assertTrue(finished.wait(5))
                self.assertIn("expected 404", client.get("/api/_acceptance").json()["latest"]["OWN-PDF"]["log"])
                version = "after"
                self.assertEqual(client.get("/api/_acceptance").json()["latest"]["OWN-PDF"]["status"], "stale")
            with TestClient(app, client=("192.0.2.1", 50000)) as outside:
                self.assertEqual(outside.get("/api/_acceptance").status_code, 404)

    def test_executor_captures_real_failed_assertion(self):
        case = replace(CASES["OWN-PDF"], command=(sys.executable, "-c", "assert 200 == 404, 'expected 404, got 200'"))
        result = execute(case)
        self.assertEqual(result["status"], "failed")
        self.assertIn("AssertionError: expected 404, got 200", result["log"])

    def test_production_has_no_acceptance_route(self):
        subprocess.run([sys.executable, "-c", """
from fastapi.testclient import TestClient
from app import app
assert TestClient(app).post('/api/_acceptance/runs',json={'target':'OWN-PDF'}).status_code == 404
assert TestClient(app).post('/api/_acceptance/route-preview',json={'tag_id':'free_chat','text':'hi'}).status_code == 404
"""], env={**os.environ, "XINGLV_ENV": "production", "XINGLV_ACCEPTANCE": "1"}, check=True)
