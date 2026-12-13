import unittest
from structured_resume import model, html_document, rich_blocks, activate, structured
from rewrite_pdf import LayoutError

class StructuredResumeTest(unittest.TestCase):
    def test_semantic_lists_and_unassigned_source_text(self):
        blocks=[{"anchor":"identity","text":"Name & profile"},
                {"anchor":"chapter","text":"项目经历"},
                {"anchor":"heading","text":"Example Project"},
                {"anchor":"body","text":"- Original"}]
        sections=[{"id":"x","anchors":["heading","body"],"has_heading":True,"text":"3. A\n4. B\n• C\n• D","confirmed":True}]
        doc=model(blocks,sections,pdf=False)
        html=html_document(doc)
        self.assertIn("Name &amp; profile",html)
        self.assertIn("项目经历",html)
        self.assertIn("<h2>Example Project</h2>",html)
        self.assertIn('<ol><li value="3">A</li><li value="4">B</li></ol>',html)
        self.assertIn("<ul><li>C</li><li>D</li></ul>",html)
        self.assertNotIn("Original",html)
        self.assertIn("@page{size:A4",html)

    def test_html_is_data_and_overlapping_anchors_fail(self):
        malicious='<script>alert(1)</script>'
        blocks=[{"anchor":"a","text":malicious}]
        sections=[{"id":"x","anchors":["a"],"text":malicious}]
        html=html_document(model(blocks,sections,pdf=False))
        self.assertNotIn("<script>",html)
        self.assertIn("&lt;script&gt;",html)
        with self.assertRaises(LayoutError):
            model(blocks,sections+[{"id":"y","anchors":["a"],"text":"bad"}],pdf=False)

    def test_activation_retains_source_ids_and_removes_pdf_plans(self):
        sections=[{"id":"x","anchors":["a"],"pdf_plan":[1],"reflow_regions":[2],"reflow_style_version":1}]
        activate(sections)
        self.assertTrue(structured(sections))
        self.assertEqual(sections[0]["anchors"],["a"])
        self.assertNotIn("pdf_plan",sections[0])
        self.assertNotIn("reflow_regions",sections[0])
