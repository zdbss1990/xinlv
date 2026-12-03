import re


DATE_COLUMN = re.compile(r"^(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?(?:\s*(?:[-–—~～至到])\s*(?:(?:19|20)\d{2}(?:\s*[-./年]\s*\d{1,2}月?)?|至今|现在|Present))?$", re.I)


def extract_pdf_blocks(page, page_number):
    """Keep line boundaries and join a right-aligned date to its title row."""
    rows = []
    for block in page.get_text("dict", flags=0, sort=True)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                rows.append({"text": text, "bbox": line["bbox"]})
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
        if best:
            left = best["bbox"]
            best["text"] += "  " + row["text"]
            best["bbox"] = [left[0], min(left[1], box[1]), box[2], max(left[3], box[3])]
            consumed.add(index)
    return [
        {**row, "page": page_number, "anchor": f"page:{page_number}:line:{index + 1}"}
        for index, row in enumerate(rows) if index not in consumed
    ]
