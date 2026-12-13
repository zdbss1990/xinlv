import unittest
import fitz
from eval.mineru_layout_lab import compare


class MineruLayoutLabTest(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.doc.new_page().insert_text((50, 70), "Project Alpha")
        self.middle = {"schema": "docvortex.middle", "schema_version": "2.0",
                       "is_full_document": True,
                       "pages": [{"page_idx": 0, "blocks": [{"type": "title",
                           "content": [{"type": "text", "content": "Project Alpha"}],
                           "bbox": [0.05, 0.05, 0.3, 0.1]}]}]}

    def tearDown(self):
        self.doc.close()

    def test_exact_match(self):
        result = compare(self.doc, self.middle)["pages"][0]
        self.assertEqual(result["native_char_recall"], 1)
        self.assertEqual(result["exact_native_lines_found"], 1)
        self.assertEqual(result["exact_lines_with_matching_location"], 1)
        self.assertEqual(result["mineru_block_types"], {"title": 1})

    def test_missing_content_is_visible(self):
        self.middle["pages"][0]["blocks"][0]["content"] = "Project"
        self.assertLess(compare(self.doc, self.middle)["pages"][0]["native_char_recall"], 1)

    def test_incomplete_or_wrong_page_rejected(self):
        self.middle["is_full_document"] = False
        with self.assertRaises(ValueError):
            compare(self.doc, self.middle)
        self.middle["is_full_document"] = True
        self.middle["pages"][0]["page_idx"] = 1
        with self.assertRaises(ValueError):
            compare(self.doc, self.middle)
