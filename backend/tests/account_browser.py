"""Run real Chromium/Vite/FastAPI with local username authentication and an isolated SQLite database."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import fitz
import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(XINGLV_ENV="test", XINGLV_ACCEPTANCE="1")
import app
from access import COOKIE

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("未验证：未安装 Playwright。")
    raise SystemExit(77)

root = Path(__file__).resolve().parents[2]
frontend = root / "xinglv-frontend"
vite = frontend / "node_modules/vite/bin/vite.js"


def free_socket():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


def sign_in(page, username):
    page.get_by_label("用户名", exact=True).fill(username)
    page.get_by_label("密码", exact=True).fill("example-password")
    page.get_by_role("button", name="登录", exact=True).click()
    page.get_by_role("button", name="退出登录", exact=True).wait_for()


if not vite.is_file() or not shutil.which("node"):
    print("未验证：缺少前端依赖。")
    raise SystemExit(77)

with sync_playwright() as p:
    chromium_path = os.getenv("CHROMIUM_PATH") or p.chromium.executable_path
    if not Path(chromium_path).is_file():
        print("未验证：未安装 Chromium。可设置 CHROMIUM_PATH 或安装 Playwright Chromium。")
        raise SystemExit(77)
    with tempfile.TemporaryDirectory(prefix="xinglv-browser-") as temp:
        with free_socket() as backend_socket, free_socket() as web_socket:
            api_port, web_port = backend_socket.getsockname()[1], web_socket.getsockname()[1]
            web_socket.close()
            url = f"http://127.0.0.1:{web_port}"
            backend = uvicorn.Server(uvicorn.Config(app.app, log_level="warning"))
            with patch.object(app, "DATABASE", str(Path(temp) / "browser.sqlite3")):
                thread = threading.Thread(target=backend.run, kwargs={"sockets": [backend_socket]}, daemon=True)
                thread.start()
                web = subprocess.Popen(["node", str(vite), "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                                       cwd=frontend, env={**os.environ, "XINGLV_DEV_API_PORT": str(api_port)})
                try:
                    deadline = time.monotonic() + 20
                    while True:
                        try:
                            if httpx.get(url + "/api/auth/me", timeout=.5, trust_env=False).status_code == 401:
                                break
                        except httpx.TransportError:
                            pass
                        if time.monotonic() >= deadline or web.poll() is not None:
                            raise RuntimeError("浏览器验收服务未启动")
                        time.sleep(.1)
                    browser = p.chromium.launch(executable_path=chromium_path, headless=True, args=["--no-sandbox"])
                    try:
                        a, b = browser.new_context(), browser.new_context()
                        page = a.new_page()
                        private_calls = []
                        page.on("request", lambda request: private_calls.append(request.url) if "/api/" in request.url and "/api/auth/" not in request.url else None)
                        page.goto(url)
                        page.get_by_role("dialog", name="登录行履").wait_for()
                        assert not private_calls, f"Expected no private requests before login, got {private_calls}"
                        page.get_by_role("button", name="注册", exact=True).click()
                        def fill_registration(tab, name):
                            tab.locator("#account-username").fill(name)
                            tab.get_by_label("密码", exact=True).fill("example-password")
                            tab.get_by_label("确认密码").fill("example-password")
                            tab.get_by_role("button", name="注册", exact=True).click()

                        fill_registration(page, "browser-a")
                        page.get_by_role("button", name="退出登录", exact=True).wait_for()
                        print("AUTH-01 Chromium: 未登录仅弹窗，注册表单可切换，登录后进入工作台。")
                        with fitz.open() as pdf:
                            pdf.new_page().insert_text((50, 60), "Private browser test")
                            original = pdf.tobytes()
                        with page.expect_response(lambda r: "/api/uploads?session_id=" in r.url and r.request.method == "POST") as upload:
                            page.locator('input[accept=".pdf,.docx,.txt,.md"]').set_input_files(
                                {"name": "account.pdf", "mimeType": "application/pdf", "buffer": original})
                        accepted = upload.value
                        assert accepted.status == 200, accepted.text()
                        resource_id = accepted.json()["id"]
                        path = f"/api/uploads/{resource_id}/pdf"
                        page.wait_for_function("""async path => (await fetch(path)).ok""", arg=path)
                        assert a.request.get(url + path).body() == original
                        other = b.new_page()
                        other.goto(url)
                        other.get_by_role("button", name="注册", exact=True).click()
                        fill_registration(other, "BROWSER-A")
                        other.locator("#account-username-error").get_by_text("已注册", exact=True).wait_for()
                        assert other.locator("#account-username").get_attribute("aria-invalid") == "true"
                        fill_registration(other, "browser-b")
                        other.get_by_role("button", name="退出登录", exact=True).wait_for()
                        other.get_by_role("button", name="退出登录", exact=True).click()
                        sign_in(other, "browser-b")
                        print("AUTH-02 Chromium: 大小写重复用户名在输入框下显示「已注册」。")
                        assert b.request.get(url + path).status == 404
                        stale = next(c["value"] for c in a.cookies() if c["name"] == COOKIE)
                        page.get_by_role("button", name="退出登录", exact=True).click()
                        page.get_by_role("dialog", name="登录行履").wait_for()
                        assert a.request.get(url + path, headers={"Cookie": COOKIE + "=" + stale}).status == 401
                        print("OWN-01 Chromium: A 上传及预览通过，B 404，退出后旧 Cookie 401。")
                        page.goto(url + "/?acceptance")
                        page.get_by_role("heading", name="研发验收").wait_for()
                        case = page.get_by_role("row", name="双账号 PDF 和退出", exact=False)
                        case.get_by_role("button", name="运行", exact=True).click()
                        case.get_by_text("通过", exact=True).wait_for(timeout=30000)
                        page.locator('pre[aria-label="验收输出"]').get_by_text("OWN-PDF 5/5", exact=False).wait_for()
                        detail = page.get_by_role("region", name="测试详情")
                        detail.get_by_text("自动化测试输出", exact=True).wait_for()
                        detail.get_by_text("OWN-PDF", exact=True).wait_for()
                        detail.get_by_text("退出码 0", exact=True).wait_for()
                        detail.get_by_text("隔离本地测试", exact=True).wait_for()
                        print("QA-UI-02 Chromium: 面板启动 OWN-PDF，展示实际五步证据、用例 ID、环境及退出码。")
                    finally:
                        browser.close()
                finally:
                    backend.should_exit = True
                    web.terminate()
                    web.wait(timeout=8)
                    thread.join(timeout=8)
