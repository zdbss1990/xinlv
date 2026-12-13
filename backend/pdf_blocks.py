import re


DATE_COLUMN = re.compile(r"^(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?(?:\s*(?:[-–—~～到]|至(?!今)|(?=至今))\s*(?:(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?|至今|现在|Present))?$", re.I)


def normalize_text_geometry(block):
    """Repair anomalous glyph ascent boxes using actual text baselines.

    Some generators report a 40pt box for an 8pt span. The insertion
    baseline remains correct; repairing only outliers preserves normal fonts.
    """
    spans=block.get("spans") or []
    repaired=[]
    changed=False
    for span in spans:
        box=span.get("bbox") or []
        origin=span.get("origin") or []
        size=span.get("size")
        if len(box)==4 and len(origin)==2 and isinstance(size,(int,float)) and size>0 and (box[3]-box[1]>size*2 or box[3]<origin[1]-size*.35 or box[1]>origin[1]+size*.35):
            span={**span,"bbox":[box[0],origin[1]-size*.95,box[2],origin[1]+size*.25]}
            changed=True
        repaired.append(span)
    boxes=[s["bbox"] for s in repaired if len(s.get("bbox") or [])==4]
    if changed and boxes:
        return {**block,"spans":repaired,"bbox":[min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]}
    return block


def normalized_blocks(blocks):
    return sorted((normalize_text_geometry(b) for b in blocks), key=lambda b:(b.get("page") or 0,(b.get("bbox") or [0,0])[1],(b.get("bbox") or [0,0])[0]))


def _span_metadata(spans):
    values = []
    for span in spans:
        text = span.get("text", "")
        if not text.strip():
            continue
        values.append({
            "text": text,
            "bbox": list(span.get("bbox", ())),
            "font": span.get("font", ""),
            "origin": list(span.get("origin", ())),
            "size": span.get("size"),
            "flags": span.get("flags", 0),
            "color": span.get("color"),
        })
    return values


def mark_vector_bullets(page, rows):
    """Recover only repeated, filled circular vector bullets adjacent to text rows.
    The raw text and geometry remain untouched for PDF rendering.
    """
    from collections import Counter
    try:
        drawings = page.get_drawings()
    except (RuntimeError, ValueError):
        return
    candidates = []
    for d in drawings:
        r = d["rect"]
        if not (d.get("fill") is not None and 2 <= r.width <= 6 and 2 <= r.height <= 6
                and abs(r.width-r.height) <= .4 and len(d.get("items", [])) >= 4
                and all(item[0] == "c" for item in d["items"])):
            continue
        cy = (r.y0+r.y1)/2
        matches = [row for row in rows if row["bbox"][1] <= cy <= row["bbox"][3]
                   and .5*(row.get("font_size") or 10) <= row["bbox"][0]-r.x1 <= 2*(row.get("font_size") or 10)
                   and not re.match(r"^[-*•●▪·◦]|^\d+[.、)]", row["text"])]
        if len(matches) == 1:
            key = (round(r.x0,1),round(r.width,1),round(matches[0]["bbox"][0],1))
            candidates.append((key,matches[0]))
    counts = Counter(key for key,_ in candidates)
    for key,row in candidates:
        if counts[key] >= 2:
            row["virtual_list_marker"] = True


def extract_pdf_blocks(page, page_number):
    """Extract page-local lines with source provenance without modifying the PDF.

    The legacy text/bbox/page/anchor/bold fields remain unchanged for existing
    consumers. Additional span and layout metadata is additive and allows later
    semantic grouping to use font hierarchy and precise source locations.
    """
    rows = []
    # Ruled tables have no reliable continuous text selection order.
    try:
        table_boxes = [table.bbox for table in page.find_tables(strategy="lines_strict").tables]
        layout_uncertain = False
    except (RuntimeError, ValueError):
        table_boxes = []
        layout_uncertain = True
    page_dict = page.get_text("dict", flags=0, sort=True)
    for block_index, block in enumerate(page_dict.get("blocks", [])):
        for line_index, line in enumerate(block.get("lines", [])):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans).strip()
            if not text:
                continue
            nonempty = [span for span in spans if span.get("text", "").strip()]
            sizes = [span.get("size") for span in nonempty if isinstance(span.get("size"), (int, float))]
            rows.append({
                "text": text,
                "bbox": list(line.get("bbox", ())),
                "bold": bool(nonempty) and all(span.get("flags", 0) & 16 for span in nonempty),
                "spans": _span_metadata(spans),
                "font": nonempty[0].get("font", "") if nonempty else "",
                "font_size": max(sizes) if sizes else None,
                "block_index": block_index,
                "line_index": line_index,
            })

    # Preserve the existing top-to-bottom / left-to-right ordering for compatibility.
    # Semantic layout analysis can use the retained x/y geometry and span metadata;
    # no lossy column merge is performed here.
    rows = [normalize_text_geometry(row) for row in rows]
    rows.sort(key=lambda row: (row["bbox"][1], row["bbox"][0]))
    titles = [row for row in rows if not DATE_COLUMN.fullmatch(row["text"])]
    consumed = set()
    for index, row in enumerate(rows):
        if not DATE_COLUMN.fullmatch(row["text"]):
            continue
        box = row["bbox"]
        best = None
        best_overlap = 0.0
        for title in titles:
            left = title["bbox"]
            if left[1] >= box[3]:
                break
            if left[2] >= box[0] or left[3] <= box[1]:
                continue
            overlap = min(left[3], box[3]) - max(left[1], box[1])
            if overlap >= 0.6 * min(left[3] - left[1], box[3] - box[1]) and overlap > best_overlap:
                best, best_overlap = title, overlap
        if best is None and index:
            previous = rows[index - 1]
            left = previous["bbox"]
            gap = box[1] - left[3]
            if (previous["bold"] and 0 <= gap <= 1.5 * (left[3] - left[1])
                    and not DATE_COLUMN.fullmatch(previous["text"])):
                best = previous
        if best:
            left = best["bbox"]
            best["text"] += "  " + row["text"]
            best["bbox"] = [min(left[0], box[0]), min(left[1], box[1]), max(left[2], box[2]), max(left[3], box[3])]
            best["spans"].extend(row["spans"])
            consumed.add(index)

    mark_vector_bullets(page, rows)
    result = []
    for index, row in enumerate(rows):
        if index in consumed:
            continue
        result.append({
            "text": row["text"],
            "bbox": row["bbox"],
            "page": page_number,
            "anchor": f"page:{page_number}:line:{index + 1}",
            "bold": row["bold"],
            **({"virtual_list_marker": True} if row.get("virtual_list_marker") else {}),
            "font": row["font"],
            "font_size": row["font_size"],
            "spans": row["spans"],
            "block_index": row["block_index"],
            "line_index": row["line_index"],
            "read_order": len(result),
            "page_height": page.cropbox.height,
            "page_rotation": page.rotation,
            "table_cell": layout_uncertain or any(
                left <= (row["bbox"][0] + row["bbox"][2]) / 2 <= right
                and top <= (row["bbox"][1] + row["bbox"][3]) / 2 <= bottom
                for left, top, right, bottom in table_boxes
            ),
        })
    return result
