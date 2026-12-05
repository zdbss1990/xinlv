"""Run locally with Playwright, Chromium and the installed frontend dependencies."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch

import fitz
from playwright.sync_api import expect, sync_playwright
import uvicorn

import app


ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:15179"


async def controlled_model(_prompt, source, emit):
    before = "使用 AntV G6 绘制节点图，点击节点展示表格数据。"
    assert before in source
    new = source.replace(before, "基于 AntV G6 绘制节点图，支持点击节点查看表格数据。")
    result = json.dumps({"text": new, "evidence": ["点击节点展示表格数据。"], "concerns": []},
                        ensure_ascii=False)
    emit(result[:30])
    await asyncio.sleep(.8)
    emit(result[30:])


def exercise(pdf):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        page.goto(URL, wait_until="networkidle")
        with page.expect_response(lambda response: "/api/uploads?session_id=" in response.url) as upload:
            page.locator('input[accept=".pdf,.docx,.txt,.md"]').set_input_files(
                {"name": "wrapped-project.pdf", "mimeType": "application/pdf", "buffer": pdf}
            )
        source = upload.value.json()["id"]
        page.get_by_role("button", name="下一页").click()
        expect(page.get_by_label("当前页")).to_have_value("2")
        fragment = page.locator('[data-pdf-page="2"] .pdf-block-hitbox').last
        fragment.hover()
        expect(fragment).to_have_attribute("data-hovered", "true")
        fragment.click()
        confirmed = page.get_by_role("checkbox", name="确认高亮范围是要改写的模块")
        if confirmed.count():
            confirmed.check()
        page.get_by_role("checkbox", name="更简洁", exact=True).click()
        page.get_by_role("button", name="引入对话", exact=True).click()
        with page.expect_response(lambda response: response.url.endswith("/runs")
                                  and response.request.method == "POST") as run_response:
            page.get_by_role("button", name="发送", exact=True).click()
        run = run_response.value.json()["run_id"]
        expect(page.get_by_text("正在生成改写建议", exact=False).first).to_be_visible()
        compare = page.locator(".rewrite-comparison")
        expect(compare).to_have_count(1)
        expect(compare.get_by_role("listitem")).to_have_count(4)
        expect(compare.locator("ins").first).to_be_visible()
        page_number = page.get_by_label("当前页").input_value()
        page.get_by_role("button", name="确认替换", exact=True).click()
        expect(page.get_by_text("已应用 · v1", exact=True)).to_be_visible()
        expect(page.get_by_label("当前页")).to_have_value(page_number)
        replacement = page.get_by_role("region", name=re.compile("已替换："))
        expect(replacement).to_contain_text("支持点击节点查看表格数据")
        assert not page.get_by_role("dialog", name="对比改写建议").count()
        page.reload()
        page.get_by_role("button", name="下一页").click()
        expect(page.get_by_label("当前页")).to_have_value(page_number)
        expect(replacement).to_contain_text("支持点击节点查看表格数据")
        page.get_by_role("button", name="撤销", exact=True).click()
        expect(page.get_by_text("已撤销 · v2", exact=True)).to_be_visible()
        expect(replacement).to_have_count(0)
        expect(page.get_by_label("当前页")).to_have_value(page_number)
        actual = page.request.get(f"{URL}/api/uploads/{source}/pdf").body()
        assert hashlib.sha256(actual).digest() == hashlib.sha256(pdf).digest()
        print(json.dumps({"run_id": run, "page": page_number, "viewport": [1366, 768], "version": 2}))
        browser.close()


def main():
    with fitz.open() as document:
        document.new_page().insert_text((40, 50), "首页", fontname="china-s")
        page = document.new_page()
        for index, line in enumerate(("项目经历", "示例项目  2024.01-2024.06", "项目描述：维护前端服务。",
                                      "项目业绩：", "1. 使用 AntV G6 绘制节点图，",
                                      "点击节点展示表格数据。", "2. 维护项目版本。")):
            page.insert_text((40, 45 + index * 22), line, fontname="china-s")
        pdf = document.tobytes()
    with tempfile.TemporaryDirectory() as temp, patch.object(app, "DATABASE", str(Path(temp) / "test.db")), \
            patch("chat.stream_model_reply", side_effect=controlled_model):
        server = uvicorn.Server(uvicorn.Config(app.app, host="127.0.0.1", port=18119, log_level="warning"))
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        web = subprocess.Popen(["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "15179", "--strictPort"],
                               cwd=ROOT / "xinglv-frontend",
                               env={**os.environ, "XINGLV_DEV_API_PORT": "18119"})
        try:
            from urllib.request import urlopen
            for _ in range(60):
                try:
                    with urlopen(URL, timeout=1):
                        break
                except OSError:
                    time.sleep(.25)
            else:
                raise RuntimeError("Frontend unavailable")
            exercise(pdf)
        finally:
            web.terminate()
            web.wait(timeout=10)
            server.should_exit = True
            worker.join(timeout=10)


if __name__ == "__main__":
    main()
