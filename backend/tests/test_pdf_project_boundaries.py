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

    def test_employment_continues_across_page_until_next_dated_title(self):
        with fitz.open() as doc:
            first = doc.new_page()
            first.insert_text((40, 50), "工作经历", fontname="china-s")
            first.insert_text((40, 80), "First Employer   2020-01 - 2021-04")
            first.insert_text((40, 100), "First result")
            first.insert_text((40, 130), "Second Employer")
            first.insert_text((440, 130), "2021-05 - 2024-06")
            first.insert_text((40, 150), "Second result")
            second = doc.new_page()
            second.insert_text((40, 50), "Second result continued")
            second.insert_text((40, 80), "Third Employer", fontname="hebo")
            second.insert_text((440, 98), "2024.07至今", fontname="china-s")
            second.insert_text((40, 120), "Third result")
            groups = group_blocks(extract_pdf_blocks(doc[0], 1) + extract_pdf_blocks(doc[1], 2))
        self.assertEqual(len(groups), 3)
        self.assertEqual([item["title"].split()[0] for item in groups], ["First", "Second", "Third"])
        self.assertEqual(groups[1]["text"], "Second result\nSecond result continued")
        self.assertEqual(groups[2]["text"], "Third result")
        self.assertEqual({region["page"] for region in groups[1]["regions"]}, {1, 2})
        self.assertLess(groups[1]["regions"][-1]["bbox"][3], groups[2]["regions"][0]["bbox"][1])
