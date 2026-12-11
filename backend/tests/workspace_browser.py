"""Workspace panel and runtime controls in real Chromium against a local backend."""
import asyncio
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    print("未验证：未安装 Playwright。")
    raise SystemExit(77)


async def controlled_stream(_messages, delta, **_):
    delta("测试生成内容。")
    while not release.is_set():
        await asyncio.sleep(.025)
    delta("生成完成。")


def open_socket():
    handle = socket.socket()
    handle.bind(("127.0.0.1", 0))
    return handle


frontend = Path(__file__).resolve().parents[2] / "xinglv-frontend"
vite = frontend / "node_modules/vite/bin/vite.js"
release = threading.Event()
with sync_playwright() as playwright:
    chromium_path = Path(os.getenv("CHROMIUM_PATH") or playwright.chromium.executable_path)
    if not chromium_path.is_file() or not vite.is_file():
        print("未验证：缺少 Chromium 或前端依赖。")
        raise SystemExit(77)
    with tempfile.TemporaryDirectory(prefix="xinglv-workspace-browser-") as folder, open_socket() as api, open_socket() as ui:
        api_port, ui_port = api.getsockname()[1], ui.getsockname()[1]
        ui.close()
        url = f"http://127.0.0.1:{ui_port}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        with patch("app.DATABASE", str(Path(folder) / "browser.sqlite3")), patch("chat_runtime.stream_chat_completion", controlled_stream):
            thread = threading.Thread(target=server.run, kwargs={"sockets": [api]}, daemon=True)
            thread.start()
            process = subprocess.Popen(["node", str(vite), "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
                                       cwd=frontend, env={**os.environ, "XINGLV_DEV_API_PORT": str(api_port)})
            try:
                deadline = time.monotonic() + 20
                with httpx.Client(trust_env=False, timeout=.6) as client:
                    while True:
                        try:
                            if client.get(url + "/api/auth/me").status_code == 401:
                                break
                        except httpx.TransportError:
                            pass
                        if time.monotonic() >= deadline:
                            raise AssertionError("工作台服务未启动")
                        time.sleep(.1)
                with playwright.chromium.launch(executable_path=str(chromium_path), args=["--no-sandbox", "--no-zygote", "--disable-gpu"]) as browser:
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    login = page.request.post(url + "/api/auth/register", data={
                        "username": "workspace-browser", "password": "isolated-test-password",
                    }, headers={"Origin": url, "X-Xinglv-Request": "1"})
                    assert login.status == 201, login.text()
                    page.goto(url)
                    composer = page.locator(".composer")
                    editor = composer.get_by_role("textbox", name="输入求职需求")
                    send = composer.get_by_role("button", name="发送", exact=True)
                    expect(send).to_be_disabled()
                    expect(page.get_by_role("combobox", name="技能")).to_have_count(1)
                    composer.get_by_text("自由对话", exact=True).click()
                    page.get_by_text("核对通勤", exact=True).click()
                    editor.fill("你多大了？")
                    send.click()
                    panel = page.get_by_role("region", name="待确认操作")
                    expect(panel.get_by_text("切换到自由对话？")).to_be_visible()
                    panel.get_by_role("button", name="保留当前模式").click()
                    expect(panel).to_have_count(0)
                    expect(composer.get_by_text("核对通勤", exact=True)).to_be_visible()
                    editor.fill("有用吗")
                    send.click()
                    expect(panel.get_by_role("button", name="补充需求")).to_be_visible()
                    expect(panel.get_by_role("button", name="填写地址")).to_have_count(0)
                    composer.get_by_text("核对通勤", exact=True).click()
                    page.get_by_text("简历优化", exact=True).click()
                    editor.fill("坐地铁到这家公司多久？")
                    send.click()
                    expect(panel.get_by_text("切换到核对通勤？")).to_be_visible()
                    page.reload()
                    expect(panel).to_be_visible()
                    panel.get_by_role("button", name="切换并继续").click()
                    expect(composer.get_by_text("核对通勤", exact=True)).to_be_visible()
                    expect(panel.get_by_role("button", name="填写地址")).to_be_visible()
                    composer.get_by_text("核对通勤", exact=True).click()
                    page.get_by_text("自由对话", exact=True).click()
                    editor.fill("讲讲怎么准备面试")
                    send.click()
                    pause = composer.get_by_role("button", name="暂停生成")
                    resume = composer.get_by_role("button", name="继续生成")
                    expect(pause).to_be_visible()
                    expect(page.get_by_role("region", name="对话").get_by_role("button", name=re.compile("暂停|继续生成"))).to_have_count(0)
                    pause.click()
                    expect(resume).to_be_visible()
                    page.reload()
                    expect(resume).to_be_visible()
                    resume.click()
                    expect(pause).to_be_visible()
                    release.set()
                    expect(page.get_by_text("测试生成内容。生成完成。", exact=True)).to_be_visible()
                    expect(send).to_be_visible()
                    print("PASS: 单模式下拉、切换面板刷新恢复、真实暂停续跑、终态回到发送（受控模型夹具）")
            finally:
                process.terminate()
                process.wait(timeout=10)
                server.should_exit = True
                thread.join(timeout=10)
