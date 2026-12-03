import hashlib
import json
import re

from fastapi import HTTPException

from pdf_blocks import DATE_COLUMN

HEADINGS = re.compile(r"^(个人优势|个人总结|自我评价|个人简介|专业技能|技能|项目经历|项目经验|工作经历|实习经历|教育经历|证书荣誉)\s*[:：]?$")
PROJECT = re.compile(
    r"^(?:项目[一二三四五六七八九十\d]*\s*[:：]|"
    r"(?![•●▪·*–—]|[-]\s|\d+[.、])[^。！？]{2,120}\s+(?:19|20)\d{2}\s*[-./年]\s*\d{1,2}\b)"
)


PROJECT_CHAPTERS = {"项目经历", "项目经验"}
EMPLOYMENT_CHAPTERS = {"工作经历", "实习经历"}
EMPLOYMENT_TITLE = re.compile(r"^(?![•●▪·*–—]|-\s|\d+[.、])([^。！？]{2,120}?)\s+((?:19|20)\d{2}.*)$")


def is_employment_title(text):
    match = EMPLOYMENT_TITLE.fullmatch(text)
    return bool(match and len(match[2]) > 4 and DATE_COLUMN.fullmatch(match[2]))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def group_blocks(blocks):
    groups = []
    chapter = ""
    for block in blocks:
        text = block["text"].strip()
        if not text:
            continue
        lines = text.splitlines()
        first = lines[0].strip()
        heading = HEADINGS.fullmatch(first)
        project = not heading and chapter in PROJECT_CHAPTERS and bool(PROJECT.match(first))
        employment = not heading and chapter in EMPLOYMENT_CHAPTERS and is_employment_title(first)
        entry = project or employment
        kind = "项目" if project else chapter
        if heading:
            chapter = heading[1]
            kind = chapter
        if heading or entry or not groups:
            groups.append({
                "id": "section:" + block["anchor"], "title": first.rstrip("：:") if heading or entry else "待确认范围",
                "kind": kind, "has_heading": bool(heading or entry),
                "confirmed": bool(entry or heading and chapter not in PROJECT_CHAPTERS | EMPLOYMENT_CHAPTERS),
                "anchors": [], "regions": [], "text": "",
            })
        group = groups[-1]
        group["anchors"].append(block["anchor"])
        if block.get("bbox") and block.get("page"):
            group["regions"].append({"page": block["page"], "bbox": block["bbox"]})
        if not (heading or entry) or len(lines) > 1:
            value = "\n".join(lines[1:]).strip() if heading or entry else text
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
