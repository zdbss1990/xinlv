import unittest

import fitz

from pdf_blocks import extract_pdf_blocks
from rewrite_sections import group_blocks


class PdfProjectBoundariesTest(unittest.TestCase):
    def test_title_and_right_date_in_separate_pdf_objects(self):
        with fitz.open() as doc:
            first = doc.new_page()
            first.insert_text((40, 60), "项目经历", fontname="china-s")
            first.insert_text((40, 82), "First Project", fontname="hebo")
            first.insert_text((440, 82), "2025-10 - Present", fontname="hebo")
            first.insert_text((40, 100), "First role")
            first.insert_text((40, 116), "First result")
            second = doc.new_page()
            second.insert_text((40, 60), "First continuation")
            second.insert_text((40, 82), "Second Project", fontname="hebo")
            second.insert_text((440, 82), "2026-06 - 2026-08", fontname="hebo")
            second.insert_text((40, 100), "Second role")
            second.insert_text((40, 116), "Second result")
            groups = group_blocks(extract_pdf_blocks(doc[0], 1) + extract_pdf_blocks(doc[1], 2))
        self.assertEqual(len(groups), 2)
        one, two = groups
        self.assertTrue(one["title"].startswith("First Project"))
        self.assertTrue(two["title"].startswith("Second Project"))
        self.assertEqual(one["text"], "First role\nFirst result\nFirst continuation")
        self.assertEqual(two["text"], "Second role\nSecond result")
        self.assertEqual({region["page"] for region in one["regions"]}, {1, 2})
        self.assertLess(max(region["bbox"][3] for region in one["regions"] if region["page"] == 2),
                        min(region["bbox"][1] for region in two["regions"]))
