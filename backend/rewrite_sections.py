import hashlib
import json
import re
from collections import Counter

from fastapi import HTTPException

from pdf_blocks import DATE_COLUMN, normalized_blocks

EDUCATION_DATE = re.compile(r"(?:19|20)\d{2}\s*[-./年~～至到—–]\s*(?:(?:19|20)\d{2}|至今|现在)?")
EDUCATION_CREDENTIAL = re.compile(r"(?:博士|硕士|本科|专科|大专|学士|研究生|MBA|EMBA|PhD|Master|Bachelor)", re.I)
EDUCATION_SCHOOL = re.compile(r"(?:大学|学院|学校|University|College|Institute)", re.I)

HEADINGS = re.compile(r"^(个人信息|职业概览|工作亮点|职业总结|个人优势|个人总结|自我评价|个人简介|专业技能|技能|项目经历|项目经验|工作经历|实习经历|教育经历|证书荣誉)\s*[:：]?$")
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


def is_education_entry(text):
    """Recognize a complete education row conservatively, not individual fields."""
    value = (text or "").strip()
    return bool(EDUCATION_DATE.search(value)
                and EDUCATION_CREDENTIAL.search(value)
                and EDUCATION_SCHOOL.search(value))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def layout_tracks(blocks):
    """Separate well-supported columns while leaving ambiguous layout read-only."""
    pages = {}
    for block in blocks:
        pages.setdefault(block.get("page"), []).append(block)
    repeated_footers = Counter(
        text for rows in pages.values()
        for text in {b["text"] for b in rows if b.get("bbox") and b["bbox"][1] > .96 * b.get("page_height", 842)}
    )
    tracks = {}
    first_page = min((page for page in pages if page is not None), default=None)
    for page, rows in pages.items():
        coordinates = [b for b in rows if b.get("bbox")]
        if page is None or not coordinates:
            tracks.setdefault("single", []).extend(rows)
            continue
        footer_y = [
            b["bbox"][1] for b in coordinates
            if b["bbox"][1] > .94 * b.get("page_height", 842)
            and (b["text"].strip() == str(page)
                 or repeated_footers[b["text"]] > 1 and b["bbox"][1] > .96 * b.get("page_height", 842))
        ]
        content = [
            b for b in coordinates
            if not (b["bbox"][1] in footer_y and
                    (b["text"].strip() == str(page) or repeated_footers[b["text"]] > 1))
            and not (page != first_page
                     and b is coordinates[0] and b["bbox"][1] < 80
                     and (b.get("font_size") or 0) >= 16
                     and re.search(r"[｜|].*(?:经历|续)", b["text"]))
        ]
        best = None
        starts = sorted({round(b["bbox"][0]) for b in content})
        for start in starts:
            if start - starts[0] < 70:
                continue
            left = [b for b in content if b["bbox"][2] <= start - 9]
            right = [b for b in content if b["bbox"][0] >= start - 2]
            if min(len(left), len(right)) < 3:
                continue
            low = max(min(b["bbox"][1] for b in left), min(b["bbox"][1] for b in right))
            high = min(max(b["bbox"][3] for b in left), max(b["bbox"][3] for b in right))
            if high - low < 32:
                continue
            def in_band(block):
                return block["bbox"][1] < high and block["bbox"][3] > low
            left_band = [b for b in left if in_band(b)]
            right_band = [b for b in right if in_band(b)
                          and not DATE_COLUMN.fullmatch(b["text"])
                          and b["bbox"][2] - b["bbox"][0] >= 25]
            # Indented metadata and staggered body lines can share a broad vertical
            # range without forming columns. Require distinct, overlapping rows.
            paired = set()
            for right_row in right_band:
                rbox = right_row["bbox"]
                match = next((b for b in left_band if b["anchor"] not in paired
                              and min(b["bbox"][3], rbox[3]) - max(b["bbox"][1], rbox[1]) >=
                              .35 * min(b["bbox"][3] - b["bbox"][1], rbox[3] - rbox[1])), None)
                if match:
                    paired.add(match["anchor"])
            score = len(paired)
            if score >= 3 and (best is None or score > best[0]):
                crossing = [b for b in content if in_band(b) and b not in left and b not in right]
                best = score, left, right, crossing, low, high
        if best:
            _, left, right, crossing, low, high = best
            # A two-column personal-information header is not a two-column
            # document. Keep the full-width resume body in its reading order.
            page_height=max(b.get("page_height",842) for b in content)
            full_width=[b for b in content if b["bbox"][1]>=high and b["bbox"][2]-b["bbox"][0]>=300]
            if high < .30*page_height and len(full_width)>=3:
                tracks.setdefault("single",[]).extend(content)
                continue
            if crossing:
                # Keep independently laid-out sections outside the ambiguous band selectable.
                for b in content:
                    box = b["bbox"]
                    blocked = box[3] > low and box[1] < high
                    tracks.setdefault("single", []).append({**b, "blocked_layout": True} if blocked else b)
                continue
            top = max(min(b["bbox"][1] for b in left), min(b["bbox"][1] for b in right))
            occupied = set()
            for label, lane in (("left", left), ("right", right)):
                lane = [b for b in lane if b["bbox"][3] >= top]
                occupied.update(b["anchor"] for b in lane)
                tracks.setdefault(label, []).extend(
                    {**b, "split_before": index == 0, "column": label} for index, b in enumerate(lane)
                )
            fixed = [{**b, "blocked_layout": True} for b in content if b["anchor"] not in occupied]
            if fixed:
                tracks = {("fixed", page): fixed, **tracks}
            continue
        tracks.setdefault("single", []).extend(content)
    return tracks


def group_blocks(blocks, *, legacy=False):
    if legacy:
        return group_track(blocks, legacy=True)
    tracks = layout_tracks(normalized_blocks(blocks))
    sections = [section for track in tracks.values() for section in group_track(track)]
    return sorted(sections, key=lambda section: section["page"] or 0)


PROJECT_ROLE_LINE = re.compile(r"^[^。！？；，,：:]{1,55}\s*[·｜|丨]\s*[^。！？；，,：:]{0,55}(?:工程师|开发|设计师|经理|负责人|架构师|实习生|主管|个人项目)(?:[^。！？；，,]{0,35})$")


def project_heading_from_layout(block, following):
    """Conservative undated project boundary: title line followed by explicit role metadata."""
    if not following or block.get("page") is None or block.get("page") != following.get("page"):
        return False
    title = block["text"].strip()
    role = following["text"].strip()
    if not (2 <= len(title) <= 120 and not re.search(r"[。！？；：:]", title)
            and not block.get("virtual_list_marker") and PROJECT_ROLE_LINE.fullmatch(role)):
        return False
    box, next_box = block.get("bbox"), following.get("bbox")
    return bool(box and next_box and abs(box[0]-next_box[0]) <= 3
                and 0 <= next_box[1]-box[3] <= max(24, 2*(box[3]-box[1])))


def project_title_with_date(text):
    # PDF date-column join uses two spaces. Support year-only / year-range headings.
    match = re.search(r"\s{2,}((?:19|20)\d{2}.*)$", text)
    return bool(match and 2 <= match.start() <= 120 and DATE_COLUMN.fullmatch(match[1]) and not re.search(r"[。！？；]", text[:match.start()]) and not re.match(r"^[-*•●▪·◦]|^\d+[.、)]",text))


def group_track(blocks, *, legacy=False):
    """Return page-scoped visual slices while preserving each logical section id."""
    logical_groups = []
    chapter = ""
    for index, block in enumerate(blocks):
        text = block["text"].strip() if block.get("page") is not None else block["text"].rstrip()
        if not text.strip():
            continue
        lines = text.splitlines()
        first = lines[0].strip()
        label = re.sub(r"^#{1,6}\s*", "", first) if not legacy else first
        decorated=re.sub(r"^[◆◇◈■▪●•]\s*","",label)
        heading = HEADINGS.fullmatch(decorated)
        if heading: label=decorated
        markdown_heading = not legacy and label != first and not heading
        if block.get("split_before"):
            chapter = ""
        following = blocks[index + 1] if index+1 < len(blocks) else None
        project = not heading and not block.get("virtual_list_marker") and chapter in PROJECT_CHAPTERS and bool(
            PROJECT.match(first) or (not legacy and (PROJECT.match(first.replace("｜", " "))
            or project_title_with_date(first) or project_heading_from_layout(block, following))))
        employment = not heading and chapter in EMPLOYMENT_CHAPTERS and (is_employment_title(first) or not legacy and is_employment_title(first.replace("｜", " ")))
        education = not heading and chapter == "教育经历" and is_education_entry(first)
        entry = project or employment or education
        kind = "项目" if project else ("学历经历" if education else chapter)
        if heading:
            chapter = heading[1]
            kind = chapter
        if heading or markdown_heading or entry or not logical_groups or block.get("split_before"):
            logical_groups.append({
                "logical_id": "section:" + block["anchor"],
                "title": label.rstrip("：:") if heading or markdown_heading or entry else
                         {"left": "左栏待确认范围", "right": "右栏待确认范围"}.get(block.get("column"), "待确认范围"),
                "kind": kind,
                "column": block.get("column"),
                "has_heading": bool(heading or markdown_heading or entry),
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
            "blocked": bool(block.get("blocked_layout") or block.get("table_cell") or block.get("page_rotation")),
            "body_text": "\n".join(lines[1:]).rstrip() if heading or markdown_heading or project or employment else (("• " if block.get("virtual_list_marker") else "") + text),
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
            body_regions = [
                {"page": item["page"], "bbox": item["bbox"]}
                for item in items if item["body_text"].strip() and item["page"] is not None and item["bbox"]
            ]
            body = "\n".join(item["body_text"] for item in items if item["body_text"].strip())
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
                **({"column": logical["column"]} if logical["column"] else {}),
                "has_heading": logical["has_heading"],
                "confirmed": logical["confirmed"],
                "anchors": anchors,
                "regions": regions,
                "body_regions": body_regions,
                "text": body,
                **({"rewrite_blocked": True} if any(item["blocked"] for item in items) else {}),
            })
    return slices




def _employment_company(title):
    """Extract an employer only when the heading has an explicit company/role separator.

    Conservative parsing avoids merging unrelated employers based on fuzzy word overlap.
    Supported separators are common in Chinese and bilingual resumes.
    """
    value = re.sub(r"（第 \d+ 页）$", "", (title or "")).strip()
    match = re.match(r"^(.{2,80}?)[\s]*(?:[｜|丨]|\s+[—–-]\s+|\s+·\s+)", value)
    if not match:
        return None
    company = match.group(1).strip(" ：:，,")
    return company if len(company) >= 2 else None


def build_business_chunks(slices):
    """Build parent business chunks with page-local child segments.

    Project slices are grouped by their logical section identity. Employment role
    entries with an explicit employer/role separator are additionally grouped by
    the exact employer name, so multiple positions at one company remain one
    company-level chunk. No fuzzy company matching is attempted.
    """
    grouped = {}
    order = []
    employer_keys = {}

    for section in slices:
        logical_id = section.get("logical_id") or section["id"]
        section_kind = section.get("kind", "")
        company = _employment_company(section.get("title", "")) if section_kind in EMPLOYMENT_CHAPTERS else None
        if company:
            key = f"employer:{company.casefold()}"
            if section.get("column"):
                key += ":" + section["column"]
            employer_keys[logical_id] = key
        else:
            key = logical_id

        if key not in grouped:
            grouped[key] = {
                "chunk_id": key,
                "section": section_kind,
                "title": company or re.sub(r"（第 \d+ 页）$", "", section.get("title", "")),
                "content_parts": [],
                "source_pages": [],
                "segments": [],
                "confirmed": True,
                "logical_ids": [],
            }
            order.append(key)

        chunk = grouped[key]
        if logical_id not in chunk["logical_ids"]:
            chunk["logical_ids"].append(logical_id)
        text = section.get("text", "").strip()
        if text:
            chunk["content_parts"].append(text)
        page = section.get("page")
        for visual_page in {r.get("page") for r in section.get("regions",[]) } | {page}:
            if visual_page is not None and visual_page not in chunk["source_pages"]:
                chunk["source_pages"].append(visual_page)
        chunk["segments"].append({
            "segment_id": section.get("slice_id") or section["id"],
            "logical_id": logical_id,
            "type": "page_slice",
            "page": page,
            "text": text,
            "anchors": list(section.get("anchors", [])),
            "regions": list(section.get("regions", [])),
        })
        chunk["confirmed"] = chunk["confirmed"] and bool(section.get("confirmed"))

    result = []
    for key in order:
        chunk = grouped[key]
        chunk["source_pages"].sort()
        chunk["content"] = "\n".join(chunk.pop("content_parts"))
        chunk.pop("logical_ids")
        result.append(chunk)
    return result

def load_document(conn, session, source):
    row = conn.execute("""
      SELECT a.blocks, r.name AS filename, r.status, r.removed
      FROM artifacts a JOIN runs r ON r.id=a.run_id WHERE r.id=? AND r.session_id=?
    """, (source, session)).fetchone()
    if not row or row["removed"] or row["status"] != "ready":
        raise HTTPException(404, "SOURCE_UNAVAILABLE")
    blocks = normalized_blocks(json.loads(row["blocks"] or "[]"))
    linked = conn.execute("""
      SELECT d.resume_id, r.active_version, r.deleted, v.sections, r.owner_user_id
      FROM rewrite_documents d JOIN resume_library r ON r.id=d.resume_id
      LEFT JOIN rewrite_versions v ON v.source_id=d.source_id AND v.version=r.active_version
      WHERE d.source_id=?
    """, (source,)).fetchone()
    if linked and not conn.execute("SELECT 1 FROM sessions WHERE id=? AND owner_user_id IS ?",
                                   (session, linked["owner_user_id"])).fetchone():
        raise HTTPException(404, "SOURCE_UNAVAILABLE")
    if linked and linked["deleted"]:
        raise HTTPException(410, "RESUME_DELETED")
    if linked and linked["sections"] is None:
        raise HTTPException(409, "MANUALLY_EDITED_VERSION")
    canonical = group_blocks(blocks)
    sections = json.loads(linked["sections"]) if linked else canonical
    if linked:
        allowed = {(s["id"], tuple(s["anchors"])) for s in canonical if not s.get("rewrite_blocked")}
        for section in sections:
            if (section["id"], tuple(section.get("anchors", []))) not in allowed:
                section["rewrite_blocked"] = True
    # Legacy persisted versions may contain multiple pages in one section. Fail closed
    # for rewrite rather than exposing a multi-page region as a single visual target.
    for section in sections:
        pages = {region.get("page") for region in section.get("regions", []) if region.get("page") is not None}
        if len(pages) > 1:
            raise HTTPException(409, "LEGACY_CROSS_PAGE_SECTION")
    return row["filename"], linked, sections, blocks


def selected_section(sections, section_id, *, require_safe=True):
    section = next((item for item in sections if item["id"] == section_id), None)
    if not section:
        raise HTTPException(404, "SECTION_UNAVAILABLE")
    pages = {region.get("page") for region in section.get("regions", []) if region.get("page") is not None}
    if len(pages) > 1:
        raise HTTPException(409, "CROSS_PAGE_SECTION")
    if section.get("page") is not None and pages and pages != {section["page"]}:
        raise HTTPException(409, "SLICE_PAGE_MISMATCH")
    if require_safe and section.get("rewrite_blocked"):
        raise HTTPException(409, "AMBIGUOUS_LAYOUT")
    return section
