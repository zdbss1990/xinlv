"""Run against the local FastAPI and Vite servers."""
import json
import sys
import os
from pathlib import Path
import tempfile

import fitz
from playwright.sync_api import sync_playwright

username, password = os.getenv("XINGLV_TEST_USERNAME"), os.getenv("XINGLV_TEST_PASSWORD")
if not username or not password:
    print("未验证：需要隔离测试环境的 XINGLV_TEST_USERNAME、XINGLV_TEST_PASSWORD。")
    sys.exit(77)
root = Path(__file__).resolve().parents[2]
extension = root / "Xinglv-Chrome-Extension"
with tempfile.TemporaryDirectory() as profile, sync_playwright() as playwright:
    context = playwright.chromium.launch_persistent_context(
        profile, executable_path=os.getenv("CHROMIUM_PATH"), channel="chromium", headless=True,
        ignore_default_args=["--disable-extensions"],
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    )
    workers = context.service_workers
    worker = workers[0] if workers else context.wait_for_event("serviceworker", timeout=10000)
    print("EXTENSION_SERVICE_WORKER", worker.url)
    page = context.pages[0]
    page.goto(os.getenv("XINGLV_TEST_URL", "http://127.0.0.1:5173"))
    page.get_by_label("用户名", exact=True).fill(username)
    page.get_by_label("密码", exact=True).fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    page.get_by_role("button", name="退出登录", exact=True).wait_for()
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 50), "PDF smoke test")
        fixture = pdf.tobytes()
    with page.expect_response(lambda response: "/api/uploads?session_id=" in response.url) as uploaded:
        page.locator('input[accept=".pdf,.docx,.txt,.md"]').set_input_files(
            {"name": "test.pdf", "mimeType": "application/pdf", "buffer": fixture}
        )
    run = uploaded.value.json()
    page.get_by_text("可预览", exact=True).wait_for()
    page.wait_for_function("document.querySelector('canvas')?.width > 500")
    page.reload()
    page.wait_for_function("document.querySelector('canvas')?.width > 500")
    print("PREVIEW_RELOAD", json.dumps(run))
