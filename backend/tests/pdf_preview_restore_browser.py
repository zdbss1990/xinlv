"""Current workspace regression: original PDF canvas, selection popup, Tag, apply and undo."""
import os,sys,json,socket,subprocess,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
import fitz,httpx,uvicorn
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(XINGLV_ENV="test",XINGLV_ACCEPTANCE="1",XINGLV_REWRITE_POLICY="evaluated")
import app

ROOT=Path(__file__).resolve().parents[2]
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]
async def controlled(_prompt,source,emit):
    emit(json.dumps({"text":"- 负责 React 页面及接口联调。","evidence":["负责 React 页面开发。"],"concerns":[]},ensure_ascii=False))
def main():
    with fitz.open() as d:
        p=d.new_page()
        for i,line in enumerate(["项目经历","示例项目  2024.01-2024.06","- 负责 React 页面开发。","- 负责 React 接口联调。"]):
            p.insert_text((40,45+23*i),line,fontname="china-s")
        original=d.tobytes()
    with tempfile.TemporaryDirectory() as tmp,patch.object(app,"DATABASE",str(Path(tmp)/"test.db")),patch("chat.stream_model_reply",controlled),patch("rewrite_policy.semantic_review",return_value={"fact_status":"consistent","goal_status":"met","feedback":[]}):
        api,web=free_port(),free_port();url=f"http://127.0.0.1:{web}"
        server=uvicorn.Server(uvicorn.Config(app.app,host="127.0.0.1",port=api,log_level="warning"))
        worker=threading.Thread(target=server.run,daemon=True);worker.start()
        child=subprocess.Popen(["npm","run","dev","--","--host","127.0.0.1","--port",str(web),"--strictPort"],cwd=ROOT/"xinglv-frontend",env={**os.environ,"XINGLV_DEV_API_PORT":str(api)},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            end=time.monotonic()+30
            while True:
                try:
                    if httpx.get(url+"/api/auth/me",timeout=1,trust_env=False).status_code==401:break
                except httpx.HTTPError:pass
                if time.monotonic()>end:raise RuntimeError("services unavailable")
                time.sleep(.2)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
                page=browser.new_page(viewport={"width":1440,"height":900})
                page.goto(url)
                page.get_by_role("dialog",name="登录行履").wait_for()
                page.get_by_role("button",name="注册",exact=True).click()
                page.locator("#account-username").fill("structured-lab")
                page.get_by_label("密码",exact=True).fill("example-password")
                page.get_by_label("确认密码").fill("example-password")
                page.get_by_role("button",name="注册",exact=True).click()
                page.get_by_role("button",name="退出登录").wait_for()
                with page.expect_response(lambda r:"/api/uploads?session_id=" in r.url and r.request.method=="POST") as upload:
                    page.locator('input[accept=".pdf,.docx,.txt,.md"]').set_input_files({"name":"fixture.pdf","mimeType":"application/pdf","buffer":original})
                source=upload.value.json()["id"]
                canvas=page.locator("canvas[aria-label='简历第 1 页']")
                expect(canvas).to_be_visible()
                expect(page.locator('iframe[title="结构化简历预览"]')).to_have_count(0)
                hit=page.locator(".pdf-block-hitbox").first
                expect(hit).to_be_visible()
                before=canvas.evaluate("c=>c.toDataURL()")
                hit.click()
                page.get_by_role("textbox",name="修改要求").wait_for()
                confirm=page.get_by_role("checkbox",name="确认高亮范围是要改写的模块")
                if confirm.count(): confirm.check()
                tag=page.get_by_role("checkbox",name="更简洁",exact=True)
                tag.click()
                expect(tag).to_have_attribute("aria-checked","true")
                page.screenshot(path=os.getenv("XINGLV_RESTORE_EVIDENCE","/tmp/xinglv-pdf-restore-browser.png"))
                page.get_by_role("button",name="引入对话",exact=True).click()
                page.get_by_role("button",name="发送",exact=True).click()
                with page.expect_request(lambda r: "/suggestions/" in r.url and r.url.endswith("/commands") and r.method=="POST") as command:
                    page.get_by_role("button",name="确认替换",exact=True).click(timeout=30000)
                assert command.value.post_data_json.get("layout_mode")!="structured"
                expect(page.get_by_text("已应用 · v1")).to_be_visible(timeout=30000)
                expect(canvas).to_be_visible()
                expect(page.locator('iframe[title="结构化简历预览"]')).to_have_count(0)
                assert page.request.get(url+f"/api/uploads/{source}/pdf").body()==original
                page.get_by_role("button",name="撤销",exact=True).click()
                expect(page.get_by_text("已撤销 · v2")).to_be_visible()
                expect(hit).to_be_visible()
                page.wait_for_function("expected => document.querySelector('canvas[aria-label=\"简历第 1 页\"]')?.toDataURL() === expected",arg=before)
                page.set_viewport_size({"width":1024,"height":768})
                expect(canvas).to_be_visible()
                browser.close()
                print("PASS: PDF canvas + original selection + Tag + version apply + pixel-identical undo (controlled model)")
        finally:
            child.terminate();child.wait(timeout=15);server.should_exit=True;worker.join(timeout=10)
if __name__=="__main__":main()
