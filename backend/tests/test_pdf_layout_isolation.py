import unittest

import fitz

from pdf_blocks import extract_pdf_blocks
from rewrite_sections import group_blocks, selected_section
from fastapi import HTTPException


class PdfLayoutIsolationTests(unittest.TestCase):
    def test_columns_have_disjoint_source_regions_and_exclude_footer(self):
        with fitz.open() as pdf:
            page = pdf.new_page()
            for x, label in ((50, "Left"), (230, "Right")):
                for y, text in ((120, "## " + label), (144, "1. " + label + " body"),
                                (168, "2. " + label + " result"), (192, "3. " + label + " projects")):
                    page.insert_text((x, y), text)
            page.insert_text((540, 810), "1")
            sections = group_blocks(extract_pdf_blocks(page, 1))
        self.assertEqual([section["title"] for section in sections], ["Left", "Right"])
        left, right = sections
        self.assertEqual(left["text"].splitlines(), ["1. Left body", "2. Left result", "3. Left projects"])
        self.assertEqual(right["text"].splitlines(), ["1. Right body", "2. Right result", "3. Right projects"])
        self.assertLess(max(r["bbox"][2] for r in left["regions"]), min(r["bbox"][0] for r in right["regions"]))
        self.assertEqual(set(left["anchors"]) & set(right["anchors"]), set())

    def test_staggered_indents_do_not_disable_personal_strengths(self):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50, 70), "个人优势", fontname="china-s")
            for index in range(4):
                y = 105 + index * 42
                page.insert_text((50, y), "Short line")
                page.insert_text((220, y + 19), "Indented supporting line")
            page.insert_text((50, 170), "A full-width statement stays within the same section. " * 2)
            sections = group_blocks(extract_pdf_blocks(page, 1))
        self.assertEqual([section["title"] for section in sections], ["个人优势"])
        self.assertFalse(sections[0].get("rewrite_blocked"))
        self.assertIn("Indented supporting line", sections[0]["text"])

    def test_rotated_and_ruled_regions_are_preview_only(self):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.set_rotation(90)
            page.insert_text((40, 60), "Rotated resume.")
            rotated = group_blocks(extract_pdf_blocks(page, 1))
            page = pdf.new_page()
            for y in (60, 90, 120):
                page.draw_line((50, y), (350, y))
            for x in (50, 200, 350):
                page.draw_line((x, 60), (x, 120))
            for x, y, text in ((65, 78, "Role"), (215, 78, "Date"),
                               (65, 108, "Engineer"), (215, 108, "2024")):
                page.insert_text((x, y), text)
            table = group_blocks(extract_pdf_blocks(page, 2))
        for sections in (rotated, table):
            self.assertTrue(sections)
            for section in sections:
                with self.assertRaises(HTTPException) as error:
                    selected_section(sections, section["id"])
                self.assertEqual(error.exception.detail, "AMBIGUOUS_LAYOUT")

    def test_decorated_headings_and_outlier_date_baseline(self):
        from pdf_blocks import normalize_text_geometry
        def row(i,text,y,x=37,right=550,size=9):
            return {"anchor":str(i),"text":text,"page":1,"bbox":[x,y-size,right,y+2],"page_height":842,
                    "spans":[{"text":text,"bbox":[x,y-size,right,y+2],"origin":[x,y],"size":size}]}
        rows=[row(1,"◆项目经历",100,44,92),row(2,"项目甲  2024.05 – 至今",130),
              row(3,"角色：工程师",146,37,120),row(4,"负责甲项目。",160),
              row(5,"项目乙  2021.03 – 2024.05",200),row(6,"负责乙项目。",216),
              row(7,"◆专业技能",240,44,92),row(8,"React、FastAPI",258)]
        # Mimic the real PDF: a date glyph moves the row bounding box 32pt up.
        rows[4]["bbox"]=[37,158,550,202]
        rows[4]["spans"].append({"text":"–","bbox":[500,158,508,166],"origin":[500,200],"size":8})
        self.assertGreater(normalize_text_geometry(rows[4])["bbox"][1],185)
        sections=group_blocks(rows)
        self.assertEqual([s["title"] for s in sections],["项目甲  2024.05 – 至今","项目乙  2021.03 – 2024.05","专业技能"])
        self.assertNotIn("负责甲项目",sections[1]["text"])

    def test_reflow_paginates_without_losing_text_and_maps_regions(self):
        import re
        from rewrite_pdf import legacy_reflow_document
        with fitz.open() as source:
            source.new_page().insert_text((45,60),"Original")
            raw=source.tobytes()
        sections=[{"id":"a","title":"项目甲","has_heading":True,"anchors":["a"],"text":"• React 中文 → 版本回滚。\n"*100},
                  {"id":"b","title":"项目乙","has_heading":True,"anchors":["b"],"text":"独立保留的相邻项目。"}]
        blocks=[{"anchor":"h","text":"项目经历"},{"anchor":"a","text":"旧项目甲"},{"anchor":"b","text":"旧项目乙"}]
        output,mapping=legacy_reflow_document(raw,blocks,sections)
        with fitz.open(stream=output,filetype="pdf") as doc:
            self.assertGreater(doc.page_count,1)
            text=re.sub(r"\s+","","".join(p.get_text() for p in doc))
            self.assertEqual(text.count("•React中文→版本回滚。"),100)
            self.assertIn("独立保留的相邻项目。",text)
            self.assertIn("项目经历",text)
            for regions in mapping.values():
                self.assertTrue(regions)
                for r in regions:
                    self.assertLessEqual(r["bbox"][3],doc[r["page"]-1].rect.height)
        self.assertGreater(len({r["page"] for r in mapping["a"]}),1)

    def test_style_reflow_preserves_vectors_image_neighbor_and_pagination(self):
        from rewrite_pdf import reflow_document
        with fitz.open() as pdf:
            p=pdf.new_page(width=400,height=550)
            p.draw_rect(fitz.Rect(15,15,385,80),color=None,fill=(.1,.3,.7))
            pix=fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,15,15),False)
            pix.clear_with(160)
            p.insert_image(fitz.Rect(330,25,355,50),pixmap=pix)
            p.insert_text((30,50),"## Project A",fontname="hebo",fontsize=15,color=(1,1,1))
            p.insert_text((30,110),"Original body has enough width for the content.",fontsize=10,color=(.2,.3,.4))
            p.insert_text((30,155),"## Project B",fontname="hebo",fontsize=14,color=(.1,.3,.7))
            p.insert_text((30,180),"Neighbor untouched.",fontname="tiro",fontsize=11,color=(.3,.1,.2))
            raw=pdf.tobytes()
            blocks=extract_pdf_blocks(p,1)
            sections=group_blocks(blocks)
            source_color=next(b["spans"][0]["color"] for b in blocks if b["text"].startswith("Original body"))
            source_header=p.get_pixmap(clip=fitz.Rect(15,15,385,80)).samples
        sections[0]["text"]="Expanded body with more detail. "*110
        output,mapping=reflow_document(raw,blocks,sections)
        with fitz.open(stream=output,filetype="pdf") as doc:
            self.assertGreater(len(doc),1)
            self.assertEqual(doc[0].get_pixmap(clip=fitz.Rect(15,15,385,80)).samples,source_header)
            self.assertTrue(any(p.get_image_info() for p in doc))
            spans=[s for p in doc for b in p.get_text("dict")["blocks"] for l in b.get("lines",[]) for s in l.get("spans",[])]
            neighbor=next(s for s in spans if s["text"]=="Neighbor untouched.")
            self.assertEqual(neighbor["font"],"Times-Roman")
            self.assertAlmostEqual(neighbor["size"],11)
            edited=next(s for s in spans if "Expanded body" in s["text"])
            self.assertAlmostEqual(edited["size"],10)
            self.assertEqual(edited["color"],source_color)
            self.assertNotIn("Original body","".join(s["text"] for s in spans))
            self.assertGreater(mapping[sections[1]["id"]][0]["page"],1)

    def test_style_reflow_moves_original_vector_list_markers(self):
        from rewrite_pdf import reflow_document
        with fitz.open() as pdf:
            p=pdf.new_page(width=400,height=550)
            p.insert_text((40,60),"## Project A",fontname="hebo")
            for y,text in [(110,"Original first item has sufficient line width."),
                           (136,"Original second item has sufficient width.")]:
                p.draw_circle((25,y-4),2,fill=(.1,.3,.7),color=None)
                p.insert_text((40,y),text,fontsize=10)
            raw=pdf.tobytes()
            blocks=extract_pdf_blocks(p,1)
            sections=group_blocks(blocks)
        self.assertEqual(sum(bool(b.get("virtual_list_marker")) for b in blocks),2)
        sections[0]["text"]="• Expanded first item with additional content.\n• Revised second item."
        output,_=reflow_document(raw,blocks,sections)
        with fitz.open(stream=output,filetype="pdf") as doc:
            text="".join(p.get_text() for p in doc)
            self.assertNotIn("•",text)
            self.assertIn("Revised second item.",text)
            dots=[d for p in doc for d in p.get_drawings() if d.get("fill") and 3.9<d["rect"].width<4.1 and 3.9<d["rect"].height<4.1]
            self.assertEqual(len(dots),2)
