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
from app import app, extract_pdf_blocks
import fitz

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
page_two_entered = threading.Event()
release_page_two = threading.Event()
extracted_pages = []

def controlled_extract(page, number):
    if "--upload-only" in sys.argv:
        extracted_pages.append(number)
        if number == 2 and not release_page_two.is_set():
            page_two_entered.set()
            if not release_page_two.wait(20):
                raise RuntimeError("page checkpoint test latch timed out")
    return extract_pdf_blocks(page, number)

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
        with patch("app.DATABASE", str(Path(folder) / "browser.sqlite3")), patch("chat_runtime.stream_chat_completion", controlled_stream), patch("app.extract_pdf_blocks", controlled_extract), patch.dict(os.environ, {"XINGLV_MAP_ENABLED": "0"}):
            thread = threading.Thread(target=server.run, kwargs={"sockets": [api]}, daemon=True)
            thread.start()
            process = subprocess.Popen(["node", str(vite), "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
                                       cwd=frontend, env={**os.environ, "XINGLV_DEV_API_PORT": str(api_port), "VITE_XINGLV_BAIDU_BROWSER_AK": "isolated-map-fixture"})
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
                    # Local SDK contract fixture; never sends a live request or claims real map rendering.
                    page.route("https://api.map.baidu.com/**", lambda route: route.fulfill(status=200, content_type="application/javascript", body="""
                      window.mapFixture={centers:[],zooms:0,click:null,lines:0};
                      window.BMap={Point:class {constructor(lng,lat){this.lng=lng;this.lat=lat}},Marker:class {},Polyline:class {},
                        Map:class {centerAndZoom(p,z){window.mapFixture.centers.push([p.lng,p.lat,z])}
                          addEventListener(n,fn){window.mapFixture.click=fn} removeEventListener(){window.mapFixture.click=null}
                          clearOverlays(){} addOverlay(p){if(p instanceof window.BMap.Polyline)window.mapFixture.lines++} destroy(){} zoomIn(){window.mapFixture.zooms++} zoomOut(){window.mapFixture.zooms--}},
                        Geocoder:class {getPoint(address,callback){window.mapFixture.region=address;callback({lng:116.45,lat:39.95})}}};
                      window.xinglvMapReady?.();
                    """))

                    login = page.request.post(url + "/api/auth/register", data={
                        "username": "workspace-browser", "password": "isolated-test-password",
                    }, headers={"Origin": url, "X-Xinglv-Request": "1"})
                    assert login.status == 201, login.text()
                    page.goto(url)
                    composer = page.locator(".composer")
                    editor = composer.get_by_role("textbox", name="输入求职需求")
                    send = composer.get_by_role("button", name="发送", exact=True)
                    expect(send).to_be_disabled()
                    if "--upload-only" in sys.argv:
                        with fitz.open() as document:
                            for number in range(1,4):
                                document.new_page().insert_text((50,50),f"Checkpoint page {number}")
                            data = document.tobytes()
                        name = "checkpoint-resume.pdf"
                        try:
                            composer.locator('input[type="file"]').set_input_files({"name":name,"mimeType":"application/pdf","buffer":data})
                            assert page_two_entered.wait(10), "page 2 not reached"
                            card = composer.locator(".composer-attachment-card").filter(has_text=name)
                            expect(card.get_by_text("正在解析 · 1 / 3 页", exact=True)).to_be_visible(timeout=10000)
                            assert card.evaluate("el=>{const a=el.getBoundingClientRect(),b=document.querySelector('.skill-control').getBoundingClientRect();return Math.abs((a.top+a.bottom-b.top-b.bottom)/2)<=1 && a.left>=b.right}")
                            editor.fill("保留草稿")
                            page.get_by_role("button",name="简历",exact=True).click()
                            expect(page.locator(".resume-gallery")).to_be_visible()
                            expect(page.locator(".resume-gallery").get_by_text(name,exact=True)).to_be_visible()
                            page.get_by_role("button",name="工作台",exact=True).click()
                            expect(card.get_by_text("正在解析 · 1 / 3 页",exact=True)).to_be_visible()
                            expect(editor).to_have_value("保留草稿")
                            expect(send).to_be_disabled()
                            card.get_by_role("button",name=name+" 操作").click()
                            page.get_by_role("menuitem",name="暂停",exact=True).click()
                            expect(card.get_by_text("已暂停 · 1 / 3 页",exact=True)).to_be_visible()
                            page.set_viewport_size({"width":375,"height":812})
                            expect(card).to_be_visible()
                            assert card.evaluate("el=>{const a=el.getBoundingClientRect(),b=el.closest('.composer').getBoundingClientRect();return a.right<=b.right+1 && a.left>=b.left-1}")
                            page.set_viewport_size({"width":1440,"height":900})
                            release_page_two.set()
                            page.reload()
                            expect(card.get_by_text("已暂停 · 1 / 3 页",exact=True)).to_be_visible()
                            if evidence := os.getenv("XINGLV_UI_EVIDENCE"):
                                Path(evidence).mkdir(parents=True,exist_ok=True)
                                composer.screenshot(path=str(Path(evidence)/"upload-paused.png"))
                            card.get_by_role("button",name=name+" 操作").click()
                            page.get_by_role("menuitem",name="继续",exact=True).click()
                            expect(card.get_by_text("可发送",exact=True)).to_be_visible(timeout=15000)
                            assert extracted_pages.count(1)==1 and extracted_pages.count(3)==1, extracted_pages
                            assert extracted_pages.count(2)==2, extracted_pages
                            page.get_by_role("button",name="简历",exact=True).click()
                            page.get_by_role("button",name="工作台",exact=True).click()
                            expect(card.get_by_text("可发送",exact=True)).to_be_visible()
                            hit=card.get_by_role("button",name="预览 "+name)
                            expect(hit).to_be_visible()
                            card.hover(position={"x":10,"y":10})
                            dismiss=card.get_by_role("button",name="从本条消息移除 "+name)
                            expect(dismiss).to_have_css("opacity","1")
                            assert dismiss.evaluate("el=>{const a=el.getBoundingClientRect(),b=el.closest('.composer-attachment-card').getBoundingClientRect();return a.top<b.top && a.right>b.right}")
                            expect(hit).to_have_css("background-color","rgba(0, 0, 0, 0)")
                            hit.click(position={"x":12,"y":12})
                            expect(card.get_by_role("button",name="关闭预览 "+name)).to_be_visible()
                            card.get_by_role("button",name="关闭预览 "+name).click()
                            expect(hit).to_be_visible()
                            if evidence:
                                card.hover(position={"x":10,"y":10})
                                composer.screenshot(path=str(Path(evidence)/"upload-ready.png"))
                            dismiss.click()
                            expect(card).to_have_count(0)
                            print("HOME-UPLOAD-BROWSER PASS: real PDF + real API; page 1 parsed once, interrupted page 2 retried, page 3 parsed once; navigation and reload restored card")
                        finally:
                            release_page_two.set()
                        sys.exit(0)
                    if "--composer-only" in sys.argv:
                        editor.fill("讲讲怎么准备面试")
                        send.click()
                        pause = composer.get_by_role("button", name="暂停生成")
                        resume = composer.get_by_role("button", name="继续生成")
                        expect(pause).to_be_visible()
                        expect(page.get_by_text("测试生成内容。", exact=True)).to_be_visible()
                        expect(page.get_by_text(re.compile("正在等待回复|正在生成回复|等待生成…"))).to_have_count(0)
                        if evidence := os.getenv("XINGLV_UI_EVIDENCE"):
                            Path(evidence).mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(Path(evidence)/"composer-running.png"))
                        pause.click()
                        expect(resume).to_be_visible()
                        resume.click()
                        expect(pause).to_be_visible()
                        release.set()
                        expect(send).to_be_visible()
                        expect(page.get_by_text("测试生成内容。生成完成。", exact=True)).to_be_visible()
                        # Controlled upload event contract for deterministic cancellation/failure UI.
                        name = "cancel-check.txt"
                        file = {"id":"cancel-check","name":name,"status":"running","generation":1,
                                "reason":"","trace_id":"","removed":0,"has_pdf":0}
                        page.route("**/api/uploads?session_id=*", lambda route: route.fulfill(status=202,json=file))
                        page.route("**/api/uploads/cancel-check/events", lambda route: route.fulfill(status=200,content_type="text/event-stream",body=""))
                        page.route("**/api/uploads/cancel-check/commands", lambda route: route.fulfill(status=200,json={**file,"status":"cancelled"}))
                        composer.locator('input[type="file"]').set_input_files({"name":name,"mimeType":"text/plain","buffer":b"test"})
                        card = composer.locator(".composer-attachment-card").filter(has_text=name)
                        expect(card).to_be_visible()
                        card.get_by_role("button",name=name+" 操作").click()
                        page.get_by_role("menuitem",name="停止",exact=True).click()
                        expect(card).to_have_count(0)
                        expect(composer.get_by_role("alert")).to_have_count(0)
                        expect(composer.get_by_text("已停止导入简历。")).to_have_count(0)
                        expect(composer.get_by_role("button",name="添加附件")).to_be_enabled()
                        file.update(id="failed-check",name="failed-check.txt",status="failed")
                        composer.locator('input[type="file"]').set_input_files({"name":"failed-check.txt","mimeType":"text/plain","buffer":b"test"})
                        expect(composer.get_by_role("alert")).to_have_text("简历处理失败，请检查文件后重试。")
                        print("HOME-COMPOSER-BROWSER PASS: real Chromium; chat API controlled stream, upload contract cancellation and failure")
                        sys.exit(0)
                    expect(page.get_by_role("combobox", name="技能")).to_have_count(1)
                    composer.get_by_text("自由对话", exact=True).click()
                    expect(page.get_by_text("核对通勤", exact=True)).to_have_count(0)
                    page.get_by_text("岗位筛选", exact=True).click()
                    commute_send = send
                    evidence = os.getenv("XINGLV_UI_EVIDENCE")
                    if evidence:
                        Path(evidence).mkdir(parents=True,exist_ok=True)
                        for name, filename in [("自由对话","free-chat"),("简历优化","resume-optimize"),("面试准备","interview-prep"),("岗位筛选","job-search")]:
                            composer.locator(".skill-control .ant-select-selection-item").click()
                            page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter(has_text=re.compile("^"+name+"$")).click()
                            page.locator(".ant-select-dropdown:visible").wait_for(state="hidden")
                            if name=="岗位筛选":
                                composer.get_by_role("button",name="添加通勤条件").click()
                            editor.fill({"自由对话":"我想转向 AI 应用开发，应该如何准备？","简历优化":"帮我优化简历中的项目经历。","面试准备":"帮我准备 AI 应用开发岗位的面试。","岗位筛选":"希望双休，不接受外包。"}[name])
                            composer.screenshot(path=str(Path(evidence)/f"{filename}.png"), animations="disabled")
                            editor.fill("")
                            if name=="岗位筛选":
                                composer.get_by_role("button",name="移除通勤条件").click()
                    editor.fill("你多大了？")
                    commute_send.click()
                    panel = page.get_by_role("region", name="待确认操作")
                    expect(panel.get_by_text("切换到自由对话？")).to_be_visible()
                    panel.get_by_role("button", name="保留当前模式").click()
                    expect(panel).to_have_count(0)
                    expect(composer.get_by_text("岗位筛选", exact=True)).to_be_visible()
                    editor.fill("有用吗")
                    commute_send.click()
                    expect(panel.get_by_role("button", name="补充需求")).to_be_visible()
                    expect(panel.get_by_role("button", name="填写地址")).to_have_count(0)
                    composer.get_by_text("岗位筛选", exact=True).click()
                    page.get_by_text("简历优化", exact=True).click()
                    editor.fill("坐地铁到这家公司多久？")
                    send.click()
                    expect(panel.get_by_text("切换到岗位筛选？")).to_be_visible()
                    page.reload()
                    expect(panel).to_be_visible()
                    panel.get_by_role("button", name="切换并继续").click()
                    expect(composer.get_by_text("岗位筛选", exact=True)).to_be_visible()
                    expect(page.get_by_text("岗位连接器尚未配置", exact=False).last).to_be_visible()
                    composer.get_by_text("岗位筛选", exact=True).click()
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
                    anchors = page.get_by_role("navigation", name="消息导航")
                    expect(anchors).to_be_visible()
                    anchors.get_by_role("button", name="跳转第 1 轮消息").click()
                    expect(anchors.get_by_role("button", name="跳转第 1 轮消息")).to_have_attribute("aria-current", "location")
                    composer.get_by_text("自由对话", exact=True).click()
                    page.get_by_text("岗位筛选", exact=True).click()
                    composer.get_by_role("combobox", name="工作地点", exact=True).click()
                    page.locator(".ant-cascader-menu-item-content").filter(has_text=re.compile("^甘肃省$")).click()
                    page.locator(".ant-cascader-menu-item-content").filter(has_text=re.compile("^兰州市$")).click()
                    page.locator(".ant-cascader-menu-item-content").filter(has_text=re.compile("^城关区$")).click()
                    composer.get_by_label("岗位名称", exact=True).fill("AI应用开发")
                    composer.get_by_role("combobox", name="薪资待遇", exact=True).click()
                    page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter(has_text=re.compile("^20–30K$")).click()
                    composer.get_by_role("button", name="更多筛选").click()
                    sizes=composer.locator(".skill-control, .resume-composer-actions > .ant-btn").evaluate_all("els=>els.map(e=>e.getBoundingClientRect().height)")
                    assert all(abs(h-36)<=1 for h in sizes), sizes
                    inline = composer.get_by_role("group", name="编辑筛选条件")
                    expect(inline).to_be_visible()
                    assert inline.evaluate("el => !!el.closest('.composer') && getComputedStyle(el).gridTemplateColumns.split(' ').length === 2")
                    evidence = os.getenv("XINGLV_UI_EVIDENCE")
                    if evidence:
                        Path(evidence).mkdir(parents=True, exist_ok=True)
                        page.locator(".ant-select-dropdown:visible").wait_for(state="hidden")
                        composer.screenshot(path=str(Path(evidence) / "job-filters.png"))
                    inline.get_by_label("指定公司", exact=True).fill("测试公司")
                    inline.get_by_role("button", name="重置更多条件").click()
                    expect(inline.get_by_label("指定公司", exact=True)).to_have_value("")
                    inline.get_by_label("指定公司", exact=True).fill("测试公司")
                    inline.get_by_role("button", name="应用筛选").click()
                    expect(inline).to_have_count(0)
                    expect(composer.get_by_label("已选条件")).to_contain_text("测试公司")
                    expect(composer.get_by_label("已选条件").locator(".ant-tag")).to_have_count(4)
                    with page.expect_request(lambda req: req.method == "POST" and "/messages?stream=true" in req.url) as job_request:
                        send.click()
                    assert job_request.value.post_data_json["conditions"] == {"city": "甘肃省 / 兰州市 / 城关区", "region_codes": ["620000", "620100", "620102"], "job_title": "AI应用开发", "salary_min_k": 20, "salary_max_k": 30, "company_name": "测试公司"}
                    expect(page.get_by_text("岗位连接器尚未配置", exact=False).last).to_be_visible()
                    composer.get_by_role("button",name="添加通勤条件").click()
                    expect(send).to_be_disabled()
                    composer.get_by_role("textbox", name="出发地", exact=True).fill("北京市海淀区西二旗")
                    alignment = composer.locator(".travel-label").evaluate_all("""labels => labels.map(label => {
                        const icon = label.querySelector("svg").getBoundingClientRect();
                        const range = document.createRange();
                        range.selectNodeContents(label.lastChild);
                        const text = range.getBoundingClientRect();
                        const radio = label.closest(".ant-radio-wrapper").querySelector(".ant-radio").getBoundingClientRect();
                        const center = rect => rect.top + rect.height / 2;
                        return [Math.abs(center(icon) - center(text)), Math.abs(center(icon) - center(radio))];
                    })""")
                    assert len(alignment) == 3 and all(delta[1] <= 1 and delta[0] <= 3 for delta in alignment), alignment
                    composer.get_by_role("radio", name="驾车").check()
                    composer.get_by_role("combobox", name="单程通勤上限", exact=True).click()
                    page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter(has_text=re.compile("^40 分钟$")).click()
                    composer.get_by_role("button", name="地图选点").first.click()
                    dialog = page.get_by_role("dialog", name="选择出发地")
                    expect(dialog).to_be_visible()
                    search = dialog.get_by_role("textbox", name="搜索地点")
                    search.click()
                    search.fill("")
                    page.wait_for_function("""() => {
                      const input=document.querySelector('.location-search input[aria-label="搜索地点"]');
                      return input && Math.abs(input.closest('.ant-input-affix-wrapper').getBoundingClientRect().height-40)<=.1
                    }""")
                    alignment=search.evaluate("""el => {
                      const rect=el.getBoundingClientRect(), parent=el.closest('.ant-input-affix-wrapper').getBoundingClientRect();
                      const style=getComputedStyle(el);
                      const contentCenter=rect.top+(parseFloat(style.borderTopWidth)+parseFloat(style.paddingTop))+(rect.height-parseFloat(style.borderTopWidth)-parseFloat(style.borderBottomWidth)-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom))/2;
                      return {delta:contentCenter-(parent.top+parent.height/2),h:parent.height,line:style.lineHeight,inputH:rect.height,pad:style.padding, parentStyle:getComputedStyle(el.parentElement).padding};
                    }""")
                    assert abs(alignment["delta"])<=1 and abs(alignment["h"]-40)<=1 and alignment["line"]=="20px", alignment
                    city_control=dialog.get_by_role("combobox", name="搜索城市")
                    dialog.locator(".ant-cascader").click()
                    dropdown=page.locator(".ant-cascader-dropdown:visible")
                    expect(dropdown).to_be_visible()
                    column=dropdown.locator(".ant-cascader-menu").first
                    assert column.evaluate("el=>getComputedStyle(el).scrollbarWidth==='none'"), "级联滚动条未隐藏"
                    column.hover()
                    column.evaluate("el=>el.scrollTop=0")
                    page.mouse.wheel(0,400)
                    page.wait_for_function("el => el.scrollTop > 0", arg=column.element_handle())
                    city_control.press("Escape")
                    expect(dropdown).to_have_count(0)
                    if evidence:
                        dialog.screenshot(path=str(Path(evidence) / "map-placeholder.png"))
                    search.fill("临时地址")
                    dialog.get_by_role("button", name="使用手动地址").click()
                    dialog.get_by_role("button", name="Close", exact=True).click()
                    expect(composer.get_by_role("textbox", name="出发地")).to_have_value("北京市海淀区西二旗")
                    composer.get_by_role("button", name="地图选点").first.click()
                    dialog.get_by_role("textbox", name="搜索地点").fill("北京市海淀区西二旗")
                    dialog.get_by_role("button", name="使用手动地址").click()
                    if evidence:
                        dialog.screenshot(path=str(Path(evidence) / "map-picker-sdk-fixture.png"))
                    dialog.get_by_role("button", name="确认地点").click()
                    expect(dialog).to_have_count(0)
                    heights= composer.locator(".location-field .ant-input-affix-wrapper, .location-field .ant-btn").evaluate_all("els=>els.map(e=>e.getBoundingClientRect().height)")
                    assert all(abs(h-40)<1 for h in heights), heights
                    if evidence:
                        composer.screenshot(path=str(Path(evidence) / "commute.png"))
                    with page.expect_request(lambda req: req.method == "POST" and "/messages?stream=true" in req.url) as commute_request:
                        commute_send.click()
                    conditions = commute_request.value.post_data_json["conditions"]
                    assert conditions["origin"] == "北京市海淀区西二旗" and conditions["travel_mode"] == "driving" and conditions["commute_max_minutes"] == 40 and "destination" not in conditions
                    expect(page.get_by_text("岗位连接器尚未配置", exact=False).last).to_be_visible()
                    composer.get_by_role("button",name="地图选点").first.click()
                    dialog=page.get_by_role("dialog", name="选择出发地")
                    expect(dialog.get_by_role("button",name="放大地图")).to_be_visible()
                    dialog.get_by_role("button",name="放大地图").click()
                    dialog.locator(".ant-cascader").click()
                    for region in ("甘肃省","兰州市","城关区"):
                        page.locator(".ant-cascader-dropdown:visible .ant-cascader-menu-item-content").filter(has_text=re.compile("^"+region+"$")).click()
                    page.wait_for_function("window.mapFixture.region==='甘肃省兰州市城关区'")
                    page.route("**/api/maps/reverse?**",lambda route: route.fulfill(status=503,content_type="application/json",body='{"detail":"MAP_BAIDU_240"}'))
                    page.evaluate("window.mapFixture.click({point:{lat:39.9,lng:116.4}})")
                    expect(dialog.get_by_text("百度地图服务权限未开启（240）",exact=False)).to_be_visible()
                    dialog.get_by_role("button",name="确认地点").click()
                    expect(composer.get_by_role("textbox",name="出发地")).to_have_value("地图选点（39.900000, 116.400000）")
                    composer.get_by_role("button",name="移除通勤条件").click()
                    expect(composer.get_by_role("textbox",name="出发地")).to_have_count(0)
                    page.set_viewport_size({"width": 850, "height": 900})
                    composer.get_by_role("button", name="更多筛选").click()
                    expect(inline).to_be_visible()
                    assert inline.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                    if evidence:
                        page.locator(".ant-select-dropdown:visible").wait_for(state="hidden")
                        composer.screenshot(path=str(Path(evidence) / "job-filters-narrow.png"))
                    composer.get_by_role("button", name="收起筛选").click()
                    composer.get_by_text("岗位筛选", exact=True).click()
                    page.get_by_text("自由对话", exact=True).click()
                    import fitz
                    with fitz.open() as pdf:
                        pdf.new_page().insert_text((50, 50), "Resume UI test")
                        raw = pdf.tobytes()
                    page.locator('input[accept=".pdf,.docx,.txt,.md"]').set_input_files({"name": "resume-ui-check.pdf", "mimeType": "application/pdf", "buffer": raw})
                    attachment = composer.locator(".composer-attachment-card").filter(has_text="resume-ui-check.pdf")
                    expect(attachment.get_by_text("可发送", exact=True)).to_be_visible(timeout=15000)
                    assert attachment.evaluate("el => el.getBoundingClientRect().bottom <= document.querySelector('.composer-message-input').getBoundingClientRect().top")
                    dismiss = attachment.get_by_role("button", name="从本条消息移除 resume-ui-check.pdf")
                    page.mouse.move(5, 5)
                    expect(dismiss).to_have_css("opacity", "0")
                    attachment.hover(position={"x": 10, "y": 10})
                    expect(dismiss).to_have_css("opacity", "1")
                    assert dismiss.evaluate("el => {const a=el.getBoundingClientRect(), b=el.closest('.composer-attachment-card').getBoundingClientRect();return b.right-a.right<12 && a.top-b.top<12}")
                    if evidence:
                        composer.screenshot(path=str(Path(evidence) / "attachment.png"))
                    dismiss.click()
                    expect(attachment).to_have_count(0)
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.get_by_role("button", name="发现职位", exact=True).click()
                    page.locator("button.job-result").first.click()
                    result_card = page.get_by_label("岗位结果卡片")
                    expect(result_card).to_be_visible()
                    expect(result_card.get_by_text("本地示例职位")).to_be_visible()
                    if evidence:
                        result_card.screenshot(path=str(Path(evidence) / "job-result.png"))
                    expect(result_card.get_by_text("待确认办公地址")).to_be_visible()
                    expect(result_card.get_by_role("button",name="核对通勤")).to_have_count(0)
                    # Seed a historical route event in the isolated browser DB, never submit retired tag.
                    import json
                    from app import db
                    with db() as conn:
                        old = conn.execute("SELECT id FROM runs WHERE name='general_qa' AND status='succeeded' LIMIT 1").fetchone()[0]
                        conn.execute("UPDATE runs SET name='commute_check' WHERE id=?", (old,))
                        route_result={"minutes":28,"distance_m":12000,"lines":[[{"lat":39.9,"lng":116.4},{"lat":39.95,"lng":116.45}]],"origin":"测试出发地","destination":"测试目的地","mode":"driving","limit":40,"within_limit":True}
                        conn.execute("UPDATE events SET payload=json_set(payload,'$.map_route',json(?)) WHERE id=(SELECT MAX(id) FROM events WHERE run_id=?)",(json.dumps(route_result),old))
                    page.get_by_role("button",name="工作台",exact=True).click()
                    page.reload()
                    detail_button=page.get_by_role("button",name="查看详细路线").last
                    expect(detail_button).to_be_visible(timeout=15000)
                    detail_button.click()
                    details=page.get_by_role("dialog",name="通勤详细路线")
                    expect(details.get_by_label("本次通勤结果")).to_contain_text("28 分钟")
                    page.wait_for_function("window.mapFixture?.lines>0")
                    details.get_by_role("button",name=re.compile(r"关\s*闭")).click()
                    expect(details).to_have_count(0)
                    detail_button.click()
                    page.wait_for_function("window.mapFixture?.lines>1")
                    details.get_by_role("button",name=re.compile(r"关\s*闭")).click()
                    print("PASS: 旧通勤路线历史首次及重复打开（隔离历史/SDK夹具）")
                    # UI-only historical rewrite projection, not a generated model result.
                    def history_with_diagnostics(route):
                        if route.request.method != "GET":
                            return route.continue_()
                        response = route.fetch()
                        if not response.ok:
                            return route.fulfill(response=response)
                        messages = response.json()
                        messages.append({"id":"qa-diagnostic-view","role":"assistant","text":"测试：已保留可核对段落","rewrite_run":"qa-isolated-run","rewrite_status":"succeeded"})
                        route.fulfill(response=response,json=messages)
                    page.route("**/api/chat/*/messages",history_with_diagnostics)
                    page.reload()
                    expect(page.get_by_text("测试：已保留可核对段落",exact=True)).to_be_visible()
                    expect(page.get_by_text("查看运行明细",exact=True)).to_have_count(0)
                    expect(page.get_by_text("模型原始回复",exact=True)).to_have_count(0)
                    print("PASS: QA-UI-02 普通聊天保留业务回复，移除研发诊断（历史投影夹具）")
                    print("PASS: 岗位筛选、通勤、附件视觉状态、窄屏及消息锚点")
                    print("PASS: 单模式下拉、切换面板刷新恢复、真实暂停续跑、终态回到发送（受控模型夹具）")
            finally:
                process.terminate()
                process.wait(timeout=10)
                server.should_exit = True
                thread.join(timeout=10)
