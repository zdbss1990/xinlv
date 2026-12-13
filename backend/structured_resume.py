"""Semantic resume document + browser layout. No PDF drawing or glyph edits.

Original import anchors remain immutable; this is a new presentation format,
not a promise to reconstruct the source PDF's visual template.
"""
from html import escape
import os
from pathlib import Path
import re
import shutil
import fitz

from rewrite_pdf import LayoutError

TEMPLATE = "xinglv-classic-v1"
CSS = """
:root{--resume-font:'Noto Sans SC','Noto Sans CJK SC','Microsoft YaHei',sans-serif;--resume-size:10.5pt;--resume-leading:1.5;--resume-accent:#2453a5;--resume-margin:14mm}
*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:#222e40;font-family:var(--resume-font);font-size:var(--resume-size);line-height:var(--resume-leading)}
main{width:210mm;max-width:100%;min-height:297mm;margin:0 auto;background:white;padding:var(--resume-margin);overflow-wrap:anywhere}
section{margin:0 0 12px;break-inside:auto;position:relative}
section[data-section-id]{cursor:pointer}
section[data-section-id]:focus-visible,section[data-active=true]{outline:2px solid #9ab9ff;outline-offset:3px}
h2{font-size:1.18em;color:var(--resume-accent);margin:0 0 5px;border-bottom:1px solid #d8e2f0;padding-bottom:3px;break-after:avoid}
p{margin:0 0 5px;orphans:2;widows:2}ul,ol{margin:0 0 6px;padding-inline-start:1.45em}li{margin:0 0 3px;orphans:2;widows:2}li::marker{color:var(--resume-accent)}
.source-fragment{margin-bottom:4px}.resume-header{margin-bottom:16px;padding-bottom:8px;border-bottom:2px solid var(--resume-accent)}.resume-header p:first-child{font-size:1.65em;font-weight:700;color:#17243a}.resume-chapter{margin-top:12px;font-weight:700;color:var(--resume-accent);break-after:avoid}
@page{size:A4;margin:14mm}
@media print{body{background:white}main{width:auto;min-height:0;max-width:none;margin:0;padding:0}section[data-section-id]{cursor:auto}section[data-active=true],section[data-section-id]:focus-visible{outline:none}h2{break-after:avoid}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""
MARKER = re.compile(r"^\s*(?:(?P<number>\d+)[.、)）．]|(?P<bullet>[•●▪·◦‣○■□]|[-*](?=\s)))\s*")


def structured(sections):
    return any(s.get("presentation") == TEMPLATE for s in sections)


def activate(sections):
    for section in sections:
        section.pop("pdf_plan",None)
        section.pop("reflow_regions",None)
        section.pop("reflow_style_version",None)
        section["presentation"]=TEMPLATE


def rich_blocks(text):
    """Preserve explicit list types and labels. All values remain plain data."""
    output=[]
    for line in text.splitlines():
        line=line.strip()
        if not line: continue
        m=MARKER.match(line)
        if not m:
            output.append({"type":"paragraph","text":line})
            continue
        value=line[m.end():]
        kind="orderedList" if m["number"] else "bulletList"
        if not output or output[-1]["type"]!=kind:
            output.append({"type":kind,"items":[]})
        item={"text":value}
        if m["number"]: item["number"]=int(m["number"])
        output[-1]["items"].append(item)
    return output


def model(blocks,sections,*,pdf=True):
    from rewrite import semantic_pdf_text
    from rewrite_sections import HEADINGS
    # Keep *all* unassigned source text (including standalone chapter headings
    # and identity details), not just editable project sections.
    by_anchor={b["anchor"]:b for b in blocks}
    positions={b["anchor"]:i for i,b in enumerate(blocks)}
    used=set()
    items=[]
    for s in sections:
        anchors=s.get("anchors",[])
        if not anchors or any(a not in positions for a in anchors) or used.intersection(anchors):
            raise LayoutError("结构化导入存在无法唯一定位的原文区域。")
        used.update(anchors)
        text=s.get("text","")
        if pdf and not s.get("structured_text"):
            text=semantic_pdf_text(text,standalone_prose=True,fold_unlabeled_prose=True)
        # Retain the actual source heading, not an inferred display title.
        title=""
        if s.get("has_heading") and not s.get("parent_id"):
            title=by_anchor[anchors[0]]["text"].splitlines()[0]
        items.append((min(positions[a] for a in anchors),{"id":s["id"],"title":title,
                      "blocks":rich_blocks(text),"editable":not s.get("rewrite_blocked"),
                      **({"role":"header"} if not s.get("kind") and not title and min(positions[a] for a in anchors)==0 else {})}))
    for b in blocks:
        if b["anchor"] not in used and b.get("text","").strip():
            cleaned=re.sub(r"^[◆◇◈■▪●•]\s*","",b["text"].strip())
            items.append((positions[b["anchor"]], {"id":None,"title":"","blocks":rich_blocks(b["text"]),"editable":False,
                         **({"role":"chapter"} if HEADINGS.fullmatch(cleaned) else {})}))
    return {"schema_version":1,"template":TEMPLATE,
            "theme":{"font_family":"Noto Sans SC","font_size_pt":10.5,"line_height":1.5,"primary_color":"#2453a5","margin_mm":14},
            "sections":[s for _,s in sorted(items,key=lambda row:row[0])]}


def document_text(document):
    lines=[]
    for section in document["sections"]:
        if section["title"]: lines.append(section["title"])
        for block in section["blocks"]:
            if block["type"]=="paragraph": lines.append(block["text"])
            else:
                for item in block["items"]:
                    marker=str(item["number"])+". " if block["type"]=="orderedList" else "• "
                    lines.append(marker+item["text"])
    return "\n".join(lines)


def html_document(document):
    pieces=[]
    for s in document["sections"]:
        attrs=(f' data-section-id="{escape(s["id"],quote=True)}" tabindex="0"' if s["id"] else "")
        css_class="resume-header" if s.get("role")=="header" else "resume-chapter" if s.get("role")=="chapter" else "source-fragment" if not s["id"] else ""
        if css_class: attrs+=f' class="{css_class}"'
        pieces.append(f"<section{attrs}>")
        if s["title"]: pieces.append("<h2>"+escape(s["title"])+"</h2>")
        for b in s["blocks"]:
            if b["type"]=="paragraph": pieces.append("<p>"+escape(b["text"])+"</p>")
            else:
                tag="ol" if b["type"]=="orderedList" else "ul"
                pieces.append("<"+tag+">")
                for i in b["items"]:
                    value=f' value="{i["number"]}"' if tag=="ol" else ""
                    pieces.append(f"<li{value}>"+escape(i["text"])+"</li>")
                pieces.append("</"+tag+">")
        pieces.append("</section>")
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<title>行履简历</title><style>'+CSS+'</style></head><body><main aria-label="结构化简历">'+
            "".join(pieces)+'</main></body></html>')


def render_pdf(document):
    """Optional server export using Chromium print CSS; editing never needs it."""
    candidates=[os.getenv("XINGLV_CHROMIUM"),shutil.which("chromium"),shutil.which("google-chrome"),
                shutil.which("msedge")]
    for env in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA"):
        if os.getenv(env):
            candidates.extend(str(Path(os.environ[env])/p) for p in ("Google/Chrome/Application/chrome.exe","Microsoft/Edge/Application/msedge.exe"))
    try:
        from playwright.sync_api import sync_playwright, Error as PlaywrightError
    except ImportError as exc:
        raise LayoutError("服务端未安装 Playwright；请在结构化预览中使用浏览器导出 PDF。") from exc
    try:
        with sync_playwright() as pw:
            browser_path=next((p for p in candidates if p and Path(p).is_file()),None)
            # Prefer the explicitly configured executable or a known system
            # Chrome; otherwise use the Playwright-managed browser.
            browser=pw.chromium.launch(executable_path=browser_path,headless=True,
                chromium_sandbox=os.getenv("XINGLV_CHROMIUM_NO_SANDBOX")!="1",timeout=30000)
            try:
                page=browser.new_page()
                page.route("**/*",lambda route:route.abort())
                page.set_content(html_document(document),wait_until="load",timeout=10000)
                page.evaluate("document.fonts.ready")
                content=page.pdf(prefer_css_page_size=True,print_background=True)
            finally:
                browser.close()
        if len(content)>30*1024*1024: raise LayoutError("导出文件超过大小限制。")
        with fitz.open(stream=content,filetype="pdf") as pdf:
            if not pdf.page_count: raise LayoutError("导出文件没有页面。")
        return content
    except (OSError,PlaywrightError) as exc:
        raise LayoutError("浏览器 PDF 导出失败，请使用预览中的打印功能。") from exc
