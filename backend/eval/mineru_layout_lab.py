"""Local-only MinerU layout comparison. Never invokes a paid LLM or uploads a PDF."""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz
from pdf_blocks import extract_pdf_blocks
from rewrite_sections import group_blocks


def compact(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", text) if not ch.isspace())


def block_text(block):
    content = block.get("content", [])
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block_text(item) for item in content if isinstance(item, dict))
    return ""


def valid_bbox(box):
    return (isinstance(box, list) and len(box) == 4
            and all(isinstance(x, (float, int)) and math.isfinite(x) and 0 <= x <= 1 for x in box)
            and box[0] < box[2] and box[1] < box[3])


def localized(row, parsed, page):
    # DocVortex 2.0 bboxes are normalized in visible page orientation.
    if page.rotation or not row.get("bbox"):
        return False
    x0, y0, x1, y1 = row["bbox"]
    x, y = (x0 + x1) / 2 / page.rect.width, (y0 + y1) / 2 / page.rect.height
    line = compact(row["text"])
    return bool(line and any(valid_bbox(b.get("bbox")) and
                b["bbox"][0] <= x <= b["bbox"][2] and b["bbox"][1] <= y <= b["bbox"][3]
                and line in compact(block_text(b)) for b in parsed))


def compare(document, middle):
    if (middle.get("schema"), middle.get("schema_version")) != ("docvortex.middle", "2.0"):
        raise ValueError("Unsupported MinerU middle JSON protocol")
    if middle.get("is_full_document") is not True:
        raise ValueError("Incomplete MinerU export")
    pages = middle["pages"]
    if [p["page_idx"] for p in pages] != list(range(len(document))):
        raise ValueError("MinerU pages do not match PDF")
    output = []
    all_native = []
    for index, page in enumerate(document):
        native = extract_pdf_blocks(page, index + 1)
        all_native.extend(native)
        parsed = pages[index]["blocks"]
        content = compact("".join(block_text(b) for b in parsed))
        lines = [compact(b["text"]) for b in native if compact(b["text"])]
        # Exact line containment ignores whitespace only, not missing text, OCR errors,
        # or reordered words. Scanned pages need human transcription ground truth.
        covered = sum(line in content for line in lines)
        native_chars = Counter("".join(lines))
        parsed_chars = Counter(content)
        output.append({
            "page": index + 1,
            "native_lines": len(lines),
            "exact_native_lines_found": covered,
            "native_char_recall": round(sum((native_chars & parsed_chars).values()) / sum(native_chars.values()), 4)
            if native_chars else None,
            "mineru_block_types": dict(Counter(b["type"] for b in parsed)),
            "blocks_with_valid_bbox": sum(valid_bbox(b.get("bbox")) for b in parsed),
            "exact_lines_with_matching_location": sum(localized(row, parsed, page) for row in native),
            "rotation_requires_manual_review": bool(page.rotation),
            "native_text_absent": not lines,
        })
    return {"pages": output, "native_sections": len(group_blocks(all_native)),
            "mineru_version": middle.get("metadata", {}).get("producer", {}).get("version"),
            "tier": middle.get("extensions", {}).get("mineru", {}).get("tier"),
            "warning": "Coverage is diagnostic only; manually verify reading order, section boundaries and coordinates."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--mineru-kit", default="mineru-kit", help="Executable in isolated MinerU environment")
    parser.add_argument("--middle-json", type=Path, help="Use an existing local full-document export instead of inference")
    parser.add_argument("--tier", choices=["flash", "basic", "standard", "advanced"], default="standard")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    start = time.monotonic()
    with fitz.open(args.pdf) as document, tempfile.TemporaryDirectory(prefix="xinglv-mineru-") as temp:
        if args.middle_json:
            result = args.middle_json
        else:
            # Stateless local mode only. No remote URL/key, no document library.
            result = Path(temp) / "result.json"
            env = {**os.environ, "MINERU_TELEMETRY_DISABLED": "1"}
            subprocess.run([args.mineru_kit, "parse", str(args.pdf.resolve()), "-o", str(result),
                            "--tier", args.tier, "--format", "middle_json"],
                           env=env, check=True, timeout=args.timeout)
        report = compare(document, json.loads(result.read_text(encoding="utf-8")))
    report["elapsed_seconds"] = round(time.monotonic() - start, 2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
