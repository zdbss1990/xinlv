import hashlib
import json
import re

from fastapi import HTTPException

HEADINGS = re.compile(r"^(个人优势|个人总结|自我评价|个人简介|专业技能|技能|项目经历|项目经验|工作经历|实习经历|教育经历|证书荣誉)\s*[:：]?$")
PROJECT = re.compile(r"^(?:项目[一二三四五六七八九十\d]*\s*[:：]|[^。！？]{2,55}\s+(?:19|20)\d{2}[./年-]\d{1,2})")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def group_blocks(blocks):
    groups = []
    chapter = ""
    project_open = False
    for block in blocks:
        text = block["text"].strip()
        if not text:
            continue
        lines = text.splitlines()
        first = lines[0].strip()
        heading = HEADINGS.fullmatch(first)
        project = bool(PROJECT.match(first)) and chapter in {"项目经历", "项目经验"}
        kind = "项目" if project else chapter
        if heading:
            chapter = heading[1]
            kind = chapter
            project_open = False
        if project:
            project_open = True
        if heading or project or not groups:
            groups.append({
                "id": "section:" + block["anchor"], "title": first.rstrip("：:") if heading or project else "待确认范围",
                "kind": kind, "has_heading": bool(heading or project), "confirmed": bool(project or heading and chapter not in {"项目经历", "项目经验"}),
                "anchors": [], "regions": [], "text": "",
            })
        group = groups[-1]
        if chapter in {"项目经历", "项目经验"} and not project_open:
            group["confirmed"] = False
        group["anchors"].append(block["anchor"])
        if block.get("bbox") and block.get("page"):
            group["regions"].append({"page": block["page"], "bbox": block["bbox"]})
        if not (heading or project) or len(lines) > 1:
            value = "\n".join(lines[1:]).strip() if heading or project else text
            group["text"] = "\n".join(filter(None, [group["text"], value]))
    return [group for group in groups if group["text"]]


def load_document(conn, session, source):
    row = conn.execute("""
      SELECT a.blocks, r.name AS filename, r.status, r.removed
      FROM artifacts a JOIN runs r ON r.id=a.run_id WHERE r.id=? AND r.session_id=?
    """, (source, session)).fetchone()
    if not row or row["removed"] or row["status"] != "ready":
        raise HTTPException(404, "SOURCE_UNAVAILABLE")
    blocks = json.loads(row["blocks"] or "[]")
    linked = conn.execute("""
      SELECT d.resume_id, r.active_version, r.deleted, v.sections
      FROM rewrite_documents d JOIN resume_library r ON r.id=d.resume_id
      LEFT JOIN rewrite_versions v ON v.source_id=d.source_id AND v.version=r.active_version
      WHERE d.source_id=?
    """, (source,)).fetchone()
    if linked and linked["deleted"]:
        raise HTTPException(410, "RESUME_DELETED")
    if linked and linked["sections"] is None:
        raise HTTPException(409, "MANUALLY_EDITED_VERSION")
    sections = json.loads(linked["sections"]) if linked else group_blocks(blocks)
    return row["filename"], linked, sections, blocks


def selected_section(sections, section_id):
    section = next((item for item in sections if item["id"] == section_id), None)
    if not section:
        raise HTTPException(404, "SECTION_UNAVAILABLE")
    return section
