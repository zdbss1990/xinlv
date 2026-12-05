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
