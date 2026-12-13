"""Isolated Chromium regression for actual rewrite candidate projection and approval."""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from unittest.mock import patch

import fitz
import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app
from rewrite import editable_units

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    raise SystemExit(77)

frontend = Path(__file__).resolve().parents[2] / "xinglv-frontend"


candidate_started=threading.Event()
candidate_release=threading.Event()

async def model(_prompt, source, emit):
    if "unit_id" in _prompt and "confirmed_fact" in _prompt:
        emit(json.dumps({"unit_id":"item-1","text":"1. 基于 React 开发页面，实际覆盖3家客户。"},ensure_ascii=False));return
    revised = source.replace("使用 React 开发前端页面。", "基于 React 开发页面。").replace("负责接口联调工作。", "负责接口联调。").replace("使用 CSS 完成页面布局。", "使用 CSS 实现布局。")
    revised = revised.replace("\n","\n\n")
    emit(json.dumps({"text": revised,
                     "evidence":["使用 React 开发前端页面。"],"concerns":[]}, ensure_ascii=False))
    candidate_started.set()
    if not await asyncio.to_thread(candidate_release.wait, 20):
        raise ValueError("candidate test latch timed out")


review_started=threading.Event()
review_release=threading.Event()
def controlled_review(*_, **kwargs):
    review_started.set()
    if not review_release.wait(20):
        raise ValueError("review test latch timed out")
    return {"fact_status":"consistent","goal_status":"met","feedback":[],"source_gaps":["实际覆盖多少客户？","处理过多少份合同？"]}


def sock():
    s=socket.socket()
    s.bind(("127.0.0.1",0))
    return s


with sync_playwright() as p, tempfile.TemporaryDirectory() as folder, sock() as api, sock() as ui:
    chrome = Path(os.getenv("CHROMIUM_PATH") or p.chromium.executable_path)
    vite = frontend / "node_modules/vite/bin/vite.js"
    if not chrome.is_file() or not vite.is_file():
        raise SystemExit(77)
    port = ui.getsockname()[1]
    ui.close()
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config(app,log_level="warning"))
    with patch("app.DATABASE",str(Path(folder)/"runtime.sqlite")), patch("chat.stream_model_reply",model), patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated"}), patch("rewrite_policy.semantic_review",side_effect=controlled_review):
        thread=threading.Thread(target=server.run,kwargs={"sockets":[api]},daemon=True)
        thread.start()
        web=subprocess.Popen(["node",str(vite),"--host","127.0.0.1","--port",str(port),"--strictPort"],cwd=frontend,
                             env={**os.environ,"XINGLV_DEV_API_PORT":str(api.getsockname()[1])})
        try:
            deadline=time.monotonic()+20
            while True:
                try:
                    if httpx.get(url+"/api/auth/me",timeout=.5,trust_env=False).status_code==401:break
                except httpx.TransportError:pass
                if time.monotonic()>deadline:raise AssertionError("server not ready")
                time.sleep(.1)
            with p.chromium.launch(executable_path=str(chrome),args=["--no-sandbox","--no-zygote","--disable-gpu"]) as browser:
                page=browser.new_page(viewport={"width":1440,"height":900})
                registered=page.request.post(url+"/api/auth/register",data={"username":"rt-browser","password":"isolated-test-password"},
                                             headers={"Origin":url,"X-Xinglv-Request":"1"})
                assert registered.status==201,registered.text()
                csrf=registered.json()["csrf_token"]
                def headers():
                    return {"Origin":url,"X-Xinglv-Request":"1","X-CSRF-Token":csrf,"Idempotency-Key":str(uuid.uuid4())}
                with page.expect_response(lambda r:r.url.endswith("/api/sessions") and r.status==201) as session_response:
                    page.goto(url)
                session=session_response.value.json()["session_id"]
                expect(page.locator(".composer")).to_be_visible()
                with fitz.open() as doc:
                    pdf=doc.new_page()
                    for i,line in enumerate(["项目经历","示例项目  2024.01-2024.06","项目业绩：","1. 使用 React 开发前端页面。","2. 负责接口联调工作。","- 使用 CSS 完成页面布局。","- 维护项目版本。"]):
                        pdf.insert_text((40,45+i*22),line,fontname="china-s")
                    raw=doc.tobytes()
                # Actual upload and run APIs, then real workbench projection and UI confirmation.
                uploaded=page.request.post(url+"/api/uploads?session_id="+session,headers=headers(),
                                           multipart={"file":{"name":"scenario.pdf","mimeType":"application/pdf","buffer":raw}})
                assert uploaded.ok,uploaded.text()
                source=uploaded.json()["id"]
                doc_path=f"/api/rewrite/{session}/sources/{source}"
                page.wait_for_function("async path => (await fetch(path)).ok",arg=doc_path)
                section=next(r for r in page.request.get(url+doc_path).json()["sections"] if "接口联调" in r["text"])
                created=page.request.post(url+f"/api/rewrite/{session}/runs",headers=headers(),data={"source_id":source,"section_id":section["id"],"version":0,"confirmed":True,"text":"突出个人贡献","shortcut_ids":["highlight_results"]})
                assert created.status==202,created.text()
                run=created.json()["run_id"]
                suggestion_path=f"/api/rewrite/{session}/suggestions/{run}"
                assert candidate_started.wait(10), "candidate generation did not start"
                page.reload()
                expect(page.get_by_text("正在优化简历…",exact=True)).to_be_visible(timeout=10000)
                expect(page.get_by_text("正在根据已有事实组织表达",exact=True)).to_be_visible(timeout=10000)
                expect(page.get_by_text("基于 React 开发页面。",exact=False)).to_have_count(0)
                expect(page.locator(".rewrite-stream-preview")).to_have_count(0)
                candidate_release.set()
                assert review_started.wait(10), "independent review did not start"
                page.reload()
                expect(page.get_by_text("正在优化简历…",exact=True)).to_be_visible(timeout=10000)
                expect(page.get_by_text("正在核对事实与写作目标",exact=True)).to_be_visible(timeout=10000)
                expect(page.get_by_text("基于 React 开发页面。",exact=False)).to_have_count(0)
                expect(page.locator(".rewrite-stream-preview")).to_have_count(0)
                expect(page.get_by_text("正在核对候选稿",exact=True)).to_have_count(0)
                review_release.set()
                page.wait_for_function("async path => {const r=await fetch(path);return r.ok && (await r.json()).state==='pending'}",arg=suggestion_path)
                page.reload()
                compare=page.locator(".rewrite-comparison")
                expect(compare).to_be_visible()
                preview=page.request.get(url+f"/api/rewrite/{session}/suggestions/{run}/pdf")
                assert preview.ok,preview.text()
                with fitz.open(stream=preview.body(),filetype="pdf") as pdf:
                    assert "基于 React" in pdf[0].get_text()
                expect(page.get_by_role("button",name="预览替换效果")).to_be_visible()
                expect(page.get_by_text("信息覆盖信号",exact=False)).to_have_count(0)
                expect(page.get_by_text("让项目成果更有说服力",exact=True)).to_be_visible()
                expect(page.get_by_role("textbox",name="实际覆盖多少客户？")).to_have_count(0)
                if evidence := os.getenv("XINGLV_RT_EVIDENCE"):
                    page.locator(".rewrite-fact-enhancement").screenshot(path=str(Path(evidence)/"scenario-01-facts-default.png"),animations="disabled")
                page.get_by_role("button",name="补充实际数据").first.click()
                expect(page.get_by_role("textbox",name="实际覆盖多少客户？")).to_be_visible()
                expect(page.get_by_role("button",name="确认并优化")).to_be_disabled()
                before=compare.get_by_role("region",name="原文").locator(".rewrite-list-marker")
                after=compare.get_by_role("region",name="AI 改写建议").locator(".rewrite-list-marker")
                expect(before).to_have_text(["1.","2.","-","-"])
                expect(after).to_have_text(["1.","2.","-","-"])
                unchanged=compare.locator(".rewrite-list-line").filter(has_text="维护项目版本。")
                expect(unchanged).to_have_count(2)
                expect(unchanged.locator("del,ins")).to_have_count(0)
                if evidence := os.getenv("XINGLV_RT_EVIDENCE"):
                    compare.screenshot(path=str(Path(evidence)/"scenario-01-comparison.png"),animations="disabled")
                    page.locator(".rewrite-fact-enhancement").screenshot(path=str(Path(evidence)/"scenario-01-optional-facts.png"),animations="disabled")
                page.get_by_role("button",name="暂不清楚").click()
                expect(page.get_by_text("处理过多少份合同？",exact=True)).to_have_count(0)
                page.reload()
                expect(page.get_by_text("实际覆盖多少客户？",exact=True)).to_be_visible()
                expect(page.get_by_text("处理过多少份合同？",exact=True)).to_have_count(0)
                page.get_by_role("button",name="补充实际数据").first.click()
                page.get_by_role("textbox",name="实际覆盖多少客户？").fill("实际覆盖3家客户")
                with page.expect_response(lambda r:r.url.endswith(f"/api/rewrite/{session}/runs") and r.request.method=="POST" and r.status==202) as child_response:
                    page.get_by_role("button",name="确认并优化").click()
                child=child_response.value.json()["run_id"]
                assert child_response.value.request.post_data_json["confirmed_fact"]=="实际覆盖多少客户？：实际覆盖3家客户"
                page.wait_for_function("async path => {const r=await fetch(path);return r.ok && (await r.json()).state==='pending'}",arg=f"/api/rewrite/{session}/suggestions/{child}")
                expect(page.get_by_role("button",name="确认替换",exact=True).first).to_be_visible()
                page.get_by_role("button",name="确认替换",exact=True).first.click()
                expect(page.get_by_text("已应用 · v1",exact=True)).to_be_visible()
                expect(page.get_by_text("当前版本 · v1",exact=True)).to_be_visible(timeout=10000)
                page.get_by_role("button",name="模拟面试",exact=True).click()
                page.get_by_role("button",name="工作台",exact=True).click()
                expect(page.get_by_text("当前版本 · v1",exact=True)).to_be_visible(timeout=10000)
                expect(page.locator(".resume-preview canvas").first).to_be_visible(timeout=15000)
                page.wait_for_function("() => {const c=document.querySelector('.resume-preview canvas');if(!c)return false; const p=c.getContext('2d').getImageData(0,0,c.width,c.height).data; return p.some((v,i)=>i%4===0&&v<150&&p[i+3]>0)}")
                if evidence:
                    page.screenshot(path=str(Path(evidence)/"scenario-01-restored-preview.png"),animations="disabled")

                page.get_by_role("button",name="撤销",exact=True).click()
                expect(page.get_by_text("已撤销 · v2",exact=True)).to_be_visible()
                assert page.request.get(url+doc_path+"/pdf/2").body()==raw
                print("RT-SCENE-BROWSER PASS: real Chromium comparison markers, confirmation, undo; actual API + controlled model")
        finally:
            review_release.set()
            web.terminate()
            web.wait(timeout=10)
            server.should_exit=True
            thread.join(timeout=10)
