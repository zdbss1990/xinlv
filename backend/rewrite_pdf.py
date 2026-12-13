"""Lay out replacements against source PDF text, then draw them in a PDF copy."""

import re

import fitz


class LayoutError(ValueError):
    pass


BASE_FONTS = {
    "Helvetica": "helv", "Helvetica-Bold": "hebo", "Helvetica-Oblique": "heit",
    "Helvetica-BoldOblique": "hebi", "Times-Roman": "tiro", "Times-Bold": "tibo",
    "Times-Italic": "tiit", "Times-BoldItalic": "tibi", "Courier": "cour",
    "Courier-Bold": "cobo", "Courier-Oblique": "coit", "Courier-BoldOblique": "cobi",
}


def source_pdf(conn, source):
    row = conn.execute("""
        SELECT CASE WHEN a.format='pdf' AND r.reason!='PDF_REPAIRED_VERIFY_PAGES'
                    THEN a.original ELSE a.preview END AS pdf
        FROM artifacts a JOIN runs r ON r.id=a.run_id WHERE r.id=?
    """, (source,)).fetchone()
    return row["pdf"] if row else None


def font_resource(document, page, name):
    if name in BASE_FONTS:
        alias = BASE_FONTS[name]
        return fitz.Font(fontname=alias), alias, None
    for xref, _, _, base, *_ in page.get_fonts():
        if base.split("+")[-1] != name.split("+")[-1]:
            continue
        buffer = document.extract_font(xref)[3]
        if buffer:
            font = fitz.Font(fontbuffer=buffer)
            return font, f"XinglvRewrite{xref}", buffer
    if name == "Heiti":
        return fitz.Font(fontname="china-s"), "china-s", None
    raise LayoutError("无法复用此选区的原字体。")


def wrap_lines(text, font, size, widths):
    result = []
    tokens = re.findall(r"[A-Za-z0-9_./+%#-]+|\S|\s+", text)
    current = ""
    for token in tokens:
        if not current and token.isspace():
            continue
        if len(result) == len(widths):
            raise LayoutError("改写正文超出原选区，请精简后重试。")
        if font.text_length(current + token, fontsize=size) <= widths[len(result)]:
            current += token
            continue
        if not current.strip() or token.isspace():
            if token.isspace() and current.strip():
                continue
            raise LayoutError("改写正文中有内容超出原选区的行宽。")
        result.append(current.rstrip())
        current = token
        if len(result) == len(widths) or font.text_length(current, fontsize=size) > widths[len(result)]:
            raise LayoutError("改写正文超出原选区，请精简后重试。")
    if current.strip():
        result.append(current.rstrip())
    return result


def make_plan(pdf_bytes, blocks, original, proposed, *, adaptive=False):
    from rewrite import semantic_pdf_lines

    if not pdf_bytes or original.get("rewrite_blocked"):
        raise LayoutError("无法安全定位原选区。")
    by_box = {(block.get("page"), tuple(block.get("bbox") or ())): block
              for block in blocks if block["anchor"] in original["anchors"]}
    raw = original["text"].strip().splitlines()
    regions = original.get("body_regions") or []
    if len(regions) != len(raw) or any(not line.strip() for line in raw):
        raise LayoutError("原选区的正文与 PDF 行坐标无法一一对应。")
    before, groups = semantic_pdf_lines(original["text"], standalone_prose=True, fold_unlabeled_prose=adaptive)
    after = proposed.strip().splitlines()
    if len(before) != len(after):
        raise LayoutError("改写正文与原选区段落无法一一对应。")

    operations = []
    reparsed = {}
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        for source, target, group in zip(before, after, groups):
            if source == target.strip():
                continue
            rows = [regions[index] for index in group]
            page_number = rows[0]["page"]
            page = document[page_number - 1]
            spans = []
            for index, region in zip(group, rows):
                block = by_box.get((page_number, tuple(region["bbox"])))
                if region["page"] != page_number or page.rotation or not block or (("• " if block.get("virtual_list_marker") else "") + block["text"]).strip() != raw[index].strip():
                    raise LayoutError("无法在原 PDF 中可靠定位需要替换的行。")
                line_spans = block.get("spans", [])
                # Older uploads may need their original PDF reparsed to supply a baseline.
                if not line_spans or any(len(span.get("origin", [])) != 2 for span in line_spans):
                    from pdf_blocks import extract_pdf_blocks
                    if page_number not in reparsed:
                        reparsed[page_number] = {item["anchor"]: item for item in extract_pdf_blocks(page, page_number)}
                    actual = reparsed[page_number].get(block["anchor"])
                    if actual and actual["bbox"] != block["bbox"]:
                        actual = None
                    line_spans = actual["spans"] if actual else []
                if not line_spans:
                    raise LayoutError("原文行缺少字体或基线信息。")
                spans.extend(line_spans)
            if raw[group[0]].startswith("• ") and by_box.get((page_number, tuple(rows[0]["bbox"])), {}).get("virtual_list_marker"):
                if not target.startswith("• "):
                    raise LayoutError("原项目符号缺失。")
                target = target[2:]
            primary = spans[0]
            style = (primary["font"], primary["size"], primary["color"])
            if not primary["size"] or any((span["size"],span["color"]) != (primary["size"],primary["color"]) for span in spans):
                raise LayoutError("该段包含混合字号或颜色，无法安全复用排版。")
            font_name = primary["font"]
            fallback = False
            try:
                if any(span["font"] != font_name for span in spans):
                    raise LayoutError("该段包含混合字体。")
                font, _, _ = font_resource(document, page, font_name)
                if any(not font.has_glyph(ord(character)) for character in target if not character.isspace()):
                    raise LayoutError("原字体缺少改写正文所需字形。")
            except LayoutError:
                if not adaptive:
                    raise
                font_name = "Heiti"
                font, _, _ = font_resource(document,page,font_name)
                if any(not font.has_glyph(ord(character)) for character in target if not character.isspace()):
                    raise LayoutError("备用字体也缺少所需字形。")
                fallback = True
            left = min(region["bbox"][0] for region in rows)
            right = max(region["bbox"][2] for region in rows)
            row_boxes = {tuple(region["bbox"]) for region in rows}
            neighbors = [fitz.Rect(block["bbox"]) for block in blocks
                         if block.get("page") == page_number and block.get("bbox")
                         and tuple(block["bbox"]) not in row_boxes]
            origins = []
            erase = []
            for region in rows:
                box = fitz.Rect(region["bbox"])
                first = next((span for span in spans if abs(span["bbox"][1] - box.y0) < 0.1), None)
                if not first:
                    raise LayoutError("原文行的基线无法可靠对齐。")
                origins.append(first["origin"])
                mid = (box.y0 + box.y1) / 2
                removal = fitz.Rect(box.x0, mid - .05, box.x1, mid + .05)
                occupied = fitz.Rect(box.x0, box.y0, right, box.y1)
                if any(removal.intersects(other) or occupied.intersects(other)
                       for other in neighbors):
                    raise LayoutError("替换可能影响相邻文字，无法安全排版。")
                erase.append(list(removal))
            # Each replacement line stays within the original paragraph's horizontal extent.
            size = primary["size"]
            widths = [right - max(left,x) + .01 for x,_ in origins]
            try:
                lines = wrap_lines(target,font,size,widths)
            except LayoutError as error:
                if not adaptive:
                    raise LayoutError(f"第 {group[0]+1} 行：{error}") from error
                # Try bounded font-size adaptation without changing the candidate.
                # Never shrink below the readable minimum or stretch the original region.
                minimum = max(8.0, round(size*.85,2))
                lines = None
                for ratio in (.95,.90,.85):
                    attempt_size = max(minimum,round(primary["size"]*ratio,2))
                    if attempt_size >= primary["size"]:
                        continue
                    try:
                        lines=wrap_lines(target,font,attempt_size,widths)
                        size=attempt_size
                        break
                    except LayoutError:
                        pass
                if lines is None:
                    raise LayoutError(f"第 {group[0]+1} 行：原版面无法安全容纳候选正文。") from error
            operations.append({"page":page_number,"erase":erase,"origins":origins[:len(lines)],
                               "lines":lines,"font":font_name,"size":size,"color":primary["color"],
                               **({"font_fallback":True} if fallback else {}),
                               **({"size_adjusted":True} if size != primary["size"] else {})})
    return operations


def render(pdf_bytes, plans):
    if not plans:
        return pdf_bytes
    by_page = {}
    for plan in plans:
        for operation in plan:
            by_page.setdefault(operation["page"], []).append(operation)
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        for number, operations in by_page.items():
            page = document[number - 1]
            fonts = {op["font"]: font_resource(document, page, op["font"]) for op in operations}
            for op in operations:
                for rect in op["erase"]:
                    page.add_redact_annot(rect, fill=False, cross_out=False)
            page.apply_redactions(images=0, graphics=0, text=0)
            for op in operations:
                _, alias, buffer = fonts[op["font"]]
                if buffer:
                    page.insert_font(fontname=alias, fontbuffer=buffer)
                rgb = fitz.sRGB_to_pdf(op["color"] or 0)
                for point, text in zip(op["origins"], op["lines"]):
                    page.insert_text(point, text, fontname=alias, fontsize=op["size"], color=rgb)
        return document.tobytes(garbage=3, deflate=True)


from collections import Counter
from statistics import median


def _chars(text):
    return Counter(c for c in text if not c.isspace())


def _copy_band(dest, source, page_index, top, bottom, y):
    """Physically remove outside text before copying a vector band."""
    if bottom-top < .01:
        return
    width = source[page_index].rect.width
    clip = fitz.Rect(0, top, width, bottom)
    with fitz.open() as piece:
        piece.insert_pdf(source, from_page=page_index, to_page=page_index)
        piece[0].clip_to_rect(clip)
        dest.show_pdf_page(fitz.Rect(0,y,width,y+bottom-top),piece,0,clip=clip)


def _wrap_styled(text, font, size, width):
    # Preserve Latin technical identifiers whenever they fit; use glyph-level
    # wrapping only for individually oversized tokens.
    line = ""
    for token in re.findall(r"[A-Za-z0-9_./+%#-]+|\s+|[^\s]",text):
        if any(not font.has_glyph(ord(ch)) for ch in token if not ch.isspace()):
            raise LayoutError("原字体缺少候选字形。")
        if token.isspace():
            if line: line+=" "
            continue
        if line and font.text_length(line+token,fontsize=size)>width:
            yield line.rstrip()
            line=""
        if font.text_length(token,fontsize=size)<=width:
            line+=token
            continue
        for ch in token:
            if line and font.text_length(line+ch,fontsize=size)>width:
                yield line.rstrip()
                line=""
            line+=ch
    if line.strip(): yield line.rstrip()


def _source_bullets(page, rows):
    """Locate only the small circular paths previously recognized as list markers."""
    result={}
    marked=[r for r in rows if r.get("virtual_list_marker")]
    if not marked: return result
    for d in page.get_drawings():
        box=d["rect"]
        if not (d.get("fill") is not None and 2<=box.width<=6 and 2<=box.height<=6
                and abs(box.width-box.height)<=.4 and len(d.get("items",[]))>=4
                and all(i[0]=="c" for i in d["items"])):
            continue
        for row in marked:
            r=fitz.Rect(row["bbox"]); size=row.get("font_size") or 10
            if r.y0<=box.y0+box.height/2<=r.y1 and .5*size<=r.x0-box.x1<=2*size:
                result[row["anchor"]]=(box,d["fill"])
    return result


def reflow_document(pdf_bytes, blocks, sections):
    """Preserve source PDF vectors and untouched text; replace only changed body bands.

    Page size remains the source size. Overflow pages are clipped at whitespace
    boundaries after composing a temporary expanded page. No whole-document
    text-only fallback is permitted.
    """
    from rewrite import semantic_pdf_lines
    if not pdf_bytes or not sections:
        raise LayoutError("缺少原文定位。")
    by_box={(b.get("page"),tuple(b.get("bbox") or [])):b for b in blocks}
    result={s["id"]:[] for s in sections}
    expected=Counter()
    with fitz.open(stream=pdf_bytes,filetype="pdf") as source, fitz.open() as output:
        for page_index, page in enumerate(source):
            number=page_index+1
            width,height=page.rect.width,page.rect.height
            attached=[s for s in sections if s.get("page")==number]
            edits=[]
            bullet_marks={}
            for section in attached:
                body=section.get("body_regions") or []
                rows=[by_box.get((number,tuple(r["bbox"]))) for r in body if r["page"]==number]
                if not rows or any(r is None for r in rows):
                    raise LayoutError("原始选区无法定位。")
                raw="\n".join(("• " if r.get("virtual_list_marker") else "")+r["text"] for r in rows)
                before, groups=semantic_pdf_lines(raw,standalone_prose=True,fold_unlabeled_prose=True)
                after=[v.strip() for v in section["text"].splitlines() if v.strip()]
                if _chars(raw)==_chars(section["text"]) and "".join(raw.split())=="".join(section["text"].split()):
                    continue
                if page.rotation or section.get("rewrite_blocked"):
                    raise LayoutError("无法安全重排此原始版面。")
                boxes=[fitz.Rect(r["bbox"]) for r in rows]
                top=min(r.y0 for r in boxes)
                bottom=max(r.y1 for r in boxes)
                left=min(r.x0 for r in boxes)
                right=max(r.x1 for r in boxes)
                spans=[sp for r in rows for sp in r.get("spans",[]) if sp.get("size") and len(sp.get("origin",[]))==2]
                if not spans:
                    raise LayoutError("原始文字缺少样式。")
                # Match paragraph style to its source paragraph whenever possible.
                placement=[]
                markers=_source_bullets(page,rows)
                bullet_marks.update(markers)
                y=top
                for i,value in enumerate(after):
                    group=groups[min(i,len(groups)-1)] if groups else [0]
                    row=rows[group[0]]
                    style=next((sp for sp in row.get("spans",[]) if sp.get("size") and len(sp.get("origin",[]))==2),spans[0])
                    size=style["size"]
                    try:
                        font,alias,buffer=font_resource(source,page,style["font"])
                        if alias == "china-s":
                            alias="XinglvStyleCJK";buffer=font.buffer
                        if any(not font.has_glyph(ord(ch)) for ch in value if not ch.isspace()):
                            raise LayoutError("missing glyph")
                    except (LayoutError,RuntimeError,ValueError):
                        # CJK subset fonts cannot contain every new glyph; preserve
                        # size and color with a CJK-compatible fallback for edited text.
                        font=fitz.Font(fontname="china-s")
                        alias="XinglvStyleFallback"
                        buffer=font.buffer
                    x=max(left,min(row["bbox"][0],right-size))
                    leading=max(size*1.5, min(size*1.8, median([b.height for b in boxes])))
                    if right-x<size*2: raise LayoutError("原文版面过窄。")
                    marker=None
                    if value.startswith("• ") and markers:
                        # Keep vector markers separate from PDF text. Matching source
                        # paragraph determines the bullet inset, radius and color.
                        old_marker=markers.get(row["anchor"]) or next(iter(markers.values()))
                        box,color=old_marker
                        marker=(row["bbox"][0]-(box.x0+box.width/2),box.width/2,color)
                        value=value[2:]
                    for line in _wrap_styled(value,font,size,right-x):
                        placement.append((x,y+size,line,alias,buffer,size,style.get("color") or 0,font.text_length(line,fontsize=size),marker))
                        marker=None
                        y+=leading
                if not placement: raise LayoutError("没有可替换正文。")
                extra=max(0,y-bottom)
                edits.append((top,bottom,extra,section,rows,placement))
            edits.sort(key=lambda e:e[0])
            if any(a[1]>b[0] for a,b in zip(edits,edits[1:])):
                raise LayoutError("多个变更选区在同一水平带交叠。")
            # Refuse only actual overlap, never erase or cover other source text.
            selected={r["anchor"] for _,_,_,_,rows,_ in edits for r in rows}
            other=[fitz.Rect(b["bbox"]) for b in blocks if b.get("page")==number and b.get("bbox") and b["anchor"] not in selected]
            for top,bottom,extra,section,rows,placement in edits:
                for x,baseline,line,alias,buffer,size,color,line_width,marker in placement:
                    if baseline-size<bottom and any(fitz.Rect(x,baseline-size,x+line_width,min(bottom,baseline+size*.2)).intersects(o) for o in other):
                        raise LayoutError("候选正文与未选区域重叠。")
            if not edits:
                output.insert_pdf(source,from_page=page_index,to_page=page_index)
                n=output.page_count
                for s in attached:
                    result[s["id"]]=[{**r,"page":n} for r in s.get("regions",[]) if r["page"]==number]
                expected.update(_chars(page.get_text()))
                continue
            with fitz.open() as cleaned, fitz.open() as composed:
                cleaned.insert_pdf(source,from_page=page_index,to_page=page_index)
                p=cleaned[0]
                original_chars=_chars(p.get_text())
                # Remove only fully covered old vector bullets; leave all other
                # artwork and underlying source text intact.
                if bullet_marks:
                    for box,_ in bullet_marks.values():
                        p.add_redact_annot(fitz.Rect(box.x0-.05,box.y0-.05,box.x1+.05,box.y1+.05),fill=False,cross_out=False)
                    p.apply_redactions(images=0,graphics=1,text=1)
                deleted=Counter()
                for _,_,_,_,rows,_ in edits:
                    for row in rows:
                        box=fitz.Rect(row["bbox"])
                        # Use the line's actual original characters, not virtual list markers.
                        deleted.update(_chars(row["text"]))
                        mid=(box.y0+box.y1)/2
                        p.add_redact_annot(fitz.Rect(box.x0,mid-.05,box.x1,mid+.05),fill=False,cross_out=False)
                p.apply_redactions(images=0,graphics=0,text=0)
                actual_remaining=_chars(p.get_text())
                if original_chars-deleted!=actual_remaining:
                    raise LayoutError("原文局部擦除完整性检查失败。")
                expected.update(actual_remaining)
                expanded=composed.new_page(width=width,height=height+sum(e[2] for e in edits))
                offset=0
                cursor=0
                inserted={}
                for top,bottom,extra,section,rows,placement in edits:
                    _copy_band(expanded,cleaned,0,cursor,bottom,cursor+offset)
                    new_regions=[]
                    for x,baseline,line,alias,buffer,size,color,line_width,marker in placement:
                        if buffer: expanded.insert_font(fontname=alias,fontbuffer=buffer)
                        expanded.insert_text((x,baseline+offset),line,fontname=alias,fontsize=size,color=fitz.sRGB_to_pdf(color))
                        expected.update(_chars(line))
                        if marker:
                            inset,radius,fill=marker
                            expanded.draw_circle((x-inset,baseline+offset-size*.35),radius,color=None,fill=fill)
                        new_regions.append([x,baseline+offset-size,x+line_width,baseline+offset+size*.2])
                    inserted[section["id"]]=new_regions
                    cursor=bottom
                    offset+=extra
                _copy_band(expanded,cleaned,0,cursor,height,cursor+offset)
                def shift(box):
                    delta=sum(e[2] for e in edits if box[1]>=e[1]-.01)
                    return [box[0],box[1]+delta,box[2],box[3]+delta]
                for s in attached:
                    # Keep header hit zones and remap untouched rows.
                    body_keys={tuple(r["bbox"]) for r in s.get("body_regions",[])}
                    keep=[shift(r["bbox"]) for r in s.get("regions",[]) if r["page"]==number and (s["id"] not in inserted or tuple(r["bbox"]) not in body_keys)]
                    result[s["id"]]=keep+inserted.get(s["id"],[])
                # Select page boundaries between actual text lines, not in a glyph.
                occupied=[fitz.Rect(l["bbox"]) for b in expanded.get_text("dict")["blocks"] for l in b.get("lines",[])]
                occupied.extend(fitz.Rect(i["bbox"]) for i in expanded.get_image_info())
                total=expanded.rect.height
                start=0
                page_ranges=[]
                while start<total-.01:
                    end=min(total,start+height)
                    if end<total:
                        for _ in range(len(occupied)+1):
                            crossing=[r.y0 for r in occupied if r.y0<end<r.y1]
                            if not crossing: break
                            end=min(crossing)-.1
                        if end<=start+height*.2:
                            raise LayoutError("无法在不切断原版元素的情况下分页。")
                    dest=output.new_page(width=width,height=height)
                    _copy_band(dest,composed,0,start,end,0)
                    page_ranges.append((output.page_count,start,end))
                    start=end
                for s in attached:
                    remapped=[]
                    for box in result[s["id"]]:
                        for n,start,end in page_ranges:
                            if box[1]<end and box[3]>start:
                                remapped.append({"page":n,"bbox":[box[0],max(0,box[1]-start),box[2],min(end-start,box[3]-start)]})
                    result[s["id"]]=remapped
        if not output.page_count or _chars("".join(p.get_text() for p in output))!=expected:
            raise LayoutError("重排前后文字完整性检查失败。")
        return output.tobytes(garbage=4,deflate=True),result


# Historical version rendering only; never use for new replacement.
# A deterministic text-first fallback. It deliberately does not paint onto old
# coordinates. Original PDF bytes are retained separately for undo / download.
def legacy_reflow_document(pdf_bytes, blocks, sections):
    """Generate a readable, paginated PDF and fresh section hit regions."""
    if not pdf_bytes or not sections:
        raise LayoutError("缺少可以重新排版的简历正文。")
    with fitz.open(stream=pdf_bytes, filetype="pdf") as original:
        if not original.page_count:
            raise LayoutError("原 PDF 没有可用页面。")
        rect = original[0].rect
        # Extremely narrow or unusual source pages use a conventional A4 sheet.
        width, height = (rect.width, rect.height) if rect.width >= 400 and rect.height >= 550 else (595,842)
    margin, bottom = 42.0, 42.0
    body_size, title_size = 10.5, 13.0
    font = fitz.Font(fontname="china-s")
    font_data = font.buffer
    alias = "XinglvReflow"
    regions = {s["id"]:[] for s in sections}
    expected = []
    owned={anchor for s in sections for anchor in s.get("anchors",[])}
    positions={b["anchor"]:i for i,b in enumerate(blocks)}
    extra=[(i,b) for i,b in enumerate(blocks) if b["anchor"] not in owned and b.get("text","").strip()]
    emitted=set()

    def wrap(value,size,available):
        # Use measured glyph widths including mixed Chinese/English. Preserve
        # every character even for a very long unbroken technical identifier.
        line=""
        used=0.0
        for ch in value:
            if not ch.isspace() and not font.has_glyph(ord(ch)):
                raise LayoutError("重新排版字体缺少正文所需字形。")
            w=font.text_length(ch,fontsize=size)
            if line and used+w>available:
                yield line.rstrip()
                line="";used=0.0
            if not line and ch.isspace():
                continue
            line+=ch;used+=w
        if line.strip():yield line.rstrip()

    with fitz.open() as doc:
        page=None
        y=margin
        def new_page():
            nonlocal page,y
            page=doc.new_page(width=width,height=height)
            page.insert_font(fontname=alias,fontbuffer=font_data)
            y=margin

        def emit(value, section_id=None, heading=False):
            nonlocal y
            size=title_size if heading else body_size
            leading=size*1.55
            for raw in value.replace("\r\n","\n").replace("\r","\n").split("\n"):
                if not raw.strip():continue
                raw=raw.strip()
                indent=12 if re.match(r"^(?:[•●▪·◦‣○■□]|[-*]\s|\d+[.、)）．]\s*)",raw) else 0
                for line in wrap(raw,size,width-2*margin-indent):
                    if page is None or y+leading>height-bottom:new_page()
                    baseline=y+size
                    page.insert_text((margin+indent,baseline),line,fontname=alias,fontsize=size,
                                     color=(.12,.22,.38) if heading else (.13,.15,.19))
                    expected.append(line)
                    if section_id:
                        regions[section_id].append({"page":page.number+1,"bbox":[margin+indent,y,width-margin,y+leading]})
                    y+=leading
            y+=5 if heading else 3

        # Preserve standalone source headings / text not assigned a section.
        # They are not editable selection targets, but must survive reflow.
        for section in sections:
            start=min((positions[a] for a in section.get("anchors",[]) if a in positions),default=len(blocks))
            for idx,block in extra:
                if idx<start and idx not in emitted:
                    emit(block["text"],heading=True);emitted.add(idx)
            if section.get("has_heading") and not section.get("parent_id"):
                title=re.sub(r"（第 \d+ 页）$","",section.get("title",""))
                if title.strip():emit(title,section["id"],heading=True)
            emit(section.get("text",""),section["id"])
            y+=6
        for idx,block in extra:
            if idx not in emitted:emit(block["text"],heading=True)
        if not doc.page_count:
            raise LayoutError("重新排版没有生成任何正文。")
        # Verify the output text before committing a version: no clipping,
        # silent character loss or omitted pages.
        compact=lambda t:re.sub(r"\s+","",t)
        actual="".join(p.get_text() for p in doc)
        if compact(actual)!=compact("".join(expected)):
            raise LayoutError("重新排版正文完整性检查未通过。")
        return doc.tobytes(garbage=4,deflate=True),regions
