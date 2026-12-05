import re


DATE_COLUMN = re.compile(r"^(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?(?:\s*(?:[-–—~～到]|至(?!今)|(?=至今))\s*(?:(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?|至今|现在|Present))?$", re.I)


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
