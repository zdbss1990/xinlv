"""Offline document-engine evaluation; no external uploads, credentials or model calls.

Use a native DOCX smoke fixture to prove style-preserving edits and Writer pagination.
PDF-import fidelity is a separate, optional comparison of already-rendered local files.
"""
import argparse
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz
from documents import convert_docx


def compact(text):
    return "".join(c for c in text if not c.isspace())


def compare_pdf(source, candidate):
    with fitz.open(source) as before, fitz.open(candidate) as after:
        a=Counter(compact("".join(p.get_text() for p in before)))
        b=Counter(compact("".join(p.get_text() for p in after)))
        return {"source_pages":len(before),"rendered_pages":len(after),
                "source_character_recall":round(sum((a&b).values())/sum(a.values()),4) if a else None,
                "warning":"Character recall is diagnostic only, not reading order or visual fidelity."}


def native_docx_proof():
    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml.ns import qn

    def bytes_of(doc):
        buffer=BytesIO();doc.save(buffer);return buffer.getvalue()

    doc=Document()
    section=doc.sections[0]
    section.top_margin=section.bottom_margin=Pt(48)
    section.left_margin=section.right_margin=Pt(42)
    heading=doc.styles.add_style("ResumeHeading", WD_STYLE_TYPE.PARAGRAPH)
    heading.font.name="Noto Sans CJK SC"
    heading.font.size=Pt(15);heading.font.bold=True;heading.font.color.rgb=RGBColor(31,78,121)
    heading.paragraph_format.keep_with_next=True
    body=doc.styles["List Bullet"]
    body.font.name="Noto Sans CJK SC";body.font.size=Pt(10)
    body.font.color.rgb=RGBColor(38,49,67)
    body.paragraph_format.space_after=Pt(6)
    # CJK font explicitly declared in the native OOXML style, rather than guessed
    # at the PDF glyph level.
    for style in (heading,body):
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"),"Noto Sans CJK SC")
    doc.add_paragraph("项目经历",style=heading)
    target=doc.add_paragraph(style=body)
    target.add_run("原始条目：支持文档预览与回滚。")
    doc.add_paragraph("邻接条目：保留原有列表与格式。",style=body)
    doc.add_paragraph("教育经历",style=heading)
    doc.add_paragraph("保留后续章节。")
    original=bytes_of(doc)
    edited=Document(BytesIO(original))
    # Only the intended native run changes. Never set paragraph.text (which
    # discards run structure), never copy PDF glyphs, never manually insert pages.
    replacement="扩展正文：支持文档预览、版本回滚与人工确认。"*105
    edited.paragraphs[1].runs[0].text=replacement
    changed=bytes_of(edited)
    reopened=Document(BytesIO(changed))
    assert reopened.paragraphs[1].style.name=="List Bullet"
    assert reopened.paragraphs[2].text=="邻接条目：保留原有列表与格式。"
    assert reopened.paragraphs[2]._p.xml==doc.paragraphs[2]._p.xml
    assert reopened.paragraphs[0]._p.xml==doc.paragraphs[0]._p.xml
    assert reopened.styles["ResumeHeading"].element.xml==doc.styles["ResumeHeading"].element.xml
    assert reopened.styles["List Bullet"].element.xml==doc.styles["List Bullet"].element.xml
    a,b=convert_docx(original),convert_docx(changed)
    if not a or not b:
        raise RuntimeError("Local LibreOffice rendering failed")
    with fitz.open(stream=a,filetype="pdf") as before,fitz.open(stream=b,filetype="pdf") as after:
        text=compact("".join(p.get_text() for p in after))
        assert compact(replacement) in text
        assert "原始条目" not in text and compact(reopened.paragraphs[2].text) in text
        assert "教育经历" in text and len(after)>len(before)
        def style_for(doc, phrase):
            for page in doc:
                for block in page.get_text("dict")["blocks"]:
                    for line in block.get("lines",[]):
                        for span in line["spans"]:
                            if phrase in compact(span["text"]):
                                return span["font"],round(span["size"],2),span["color"]
            raise AssertionError("Rendered style text missing")
        assert style_for(before,"项目经历")==style_for(after,"项目经历")
        assert style_for(before,"邻接条目")==style_for(after,"邻接条目")
        return {"native_source_pages":len(before),"native_edited_pages":len(after),
                "native_style_and_list_preserved":True,"text_readback":True,
                "scope":"Synthetic native DOCX proof; not conversion fidelity of arbitrary PDFs."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare",nargs=2,metavar=("SOURCE_PDF","RENDERED_PDF"))
    args=parser.parse_args()
    print(json.dumps(compare_pdf(*args.compare) if args.compare else native_docx_proof(),ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
