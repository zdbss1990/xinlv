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
    """Return page-scoped visual slices while preserving each logical section id."""
    logical_groups = []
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
        if heading or entry or not logical_groups:
            logical_groups.append({
                "logical_id": "section:" + block["anchor"],
                "title": first.rstrip("：:") if heading or entry else "待确认范围",
                "kind": kind,
                "has_heading": bool(heading or entry),
                "confirmed": bool(entry or heading and chapter not in PROJECT_CHAPTERS | EMPLOYMENT_CHAPTERS),
                "items": [],
            })
        logical = logical_groups[-1]
        logical["items"].append({
            "anchor": block["anchor"],
            "page": block.get("page"),
            "bbox": block.get("bbox"),
            "text": text,
            "is_heading_or_entry": bool(heading or entry),
            "line_count": len(lines),
            "body_text": "\n".join(lines[1:]).strip() if heading or entry else text,
        })

    slices = []
    for logical in logical_groups:
        buckets = {}
        for item in logical["items"]:
            buckets.setdefault(item["page"], []).append(item)
        pages = list(buckets)
        for page, items in buckets.items():
            anchors = [item["anchor"] for item in items]
            regions = [
                {"page": page, "bbox": item["bbox"]}
                for item in items if page is not None and item["bbox"]
            ]
            body = "\n".join(item["body_text"] for item in items
                             if not item["is_heading_or_entry"] or item["line_count"] > 1)
            if not body.strip():
                continue
            is_multipage = len(pages) > 1 and page is not None
            first_anchor = anchors[0]
            slice_id = logical["logical_id"] if not is_multipage or page == pages[0] else "section:" + first_anchor
            title = logical["title"] + (f"（第 {page} 页）" if is_multipage else "")
            slices.append({
                "id": slice_id,
                "logical_id": logical["logical_id"],
                "parent_id": logical["logical_id"] if is_multipage and slice_id != logical["logical_id"] else None,
                "slice_id": f"{logical['logical_id']}:page:{page}" if page is not None else logical["logical_id"],
                "page": page,
                "title": title,
                "kind": logical["kind"],
                "has_heading": logical["has_heading"],
                "confirmed": logical["confirmed"],
                "anchors": anchors,
                "regions": regions,
                "text": body,
            })
    return slices




def build_business_chunks(slices):
    """Aggregate page-local visual slices into complete semantic business chunks.

    A chunk is the parent business unit (e.g. one employer or one project).
    Its segments remain page-local so PDF highlighting never spans pages.
    """
    grouped = {}
    order = []
    for section in slices:
        chunk_id = section.get("logical_id") or section["id"]
        if chunk_id not in grouped:
            grouped[chunk_id] = {
                "chunk_id": chunk_id,
                "section": section.get("kind", ""),
                "title": re.sub(r"（第 \d+ 页）$", "", section.get("title", "")),
                "content_parts": [],
                "source_pages": [],
                "segments": [],
                "confirmed": True,
            }
            order.append(chunk_id)
        chunk = grouped[chunk_id]
        text = section.get("text", "").strip()
        if text:
            chunk["content_parts"].append(text)
        page = section.get("page")
        if page is not None and page not in chunk["source_pages"]:
            chunk["source_pages"].append(page)
        chunk["segments"].append({
            "segment_id": section.get("slice_id") or section["id"],
            "type": "page_slice",
            "page": page,
            "text": text,
            "anchors": list(section.get("anchors", [])),
            "regions": list(section.get("regions", [])),
        })
        chunk["confirmed"] = chunk["confirmed"] and bool(section.get("confirmed"))
    result = []
    for chunk_id in order:
        chunk = grouped[chunk_id]
        chunk["source_pages"].sort()
        chunk["content"] = "\\n".join(chunk.pop("content_parts"))
        result.append(chunk)
    return result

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
    # Legacy persisted versions may contain multiple pages in one section. Fail closed
    # for rewrite rather than exposing a multi-page region as a single visual target.
    for section in sections:
        pages = {region.get("page") for region in section.get("regions", []) if region.get("page") is not None}
        if len(pages) > 1:
            raise HTTPException(409, "LEGACY_CROSS_PAGE_SECTION")
    return row["filename"], linked, sections, blocks


def selected_section(sections, section_id):
    section = next((item for item in sections if item["id"] == section_id), None)
    if not section:
        raise HTTPException(404, "SECTION_UNAVAILABLE")
    pages = {region.get("page") for region in section.get("regions", []) if region.get("page") is not None}
    if len(pages) > 1:
        raise HTTPException(409, "CROSS_PAGE_SECTION")
    if section.get("page") is not None and pages and pages != {section["page"]}:
        raise HTTPException(409, "SLICE_PAGE_MISMATCH")
    return section
