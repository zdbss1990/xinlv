import unittest
from rewrite_patch import apply_patch

class PatchTest(unittest.TestCase):
    def setUp(self):
        self.parent="项目简介\n- 审查：完成审查工作台。\n- 比对：文档差异定位。\n- 会话：保持状态。"
    def test_fact_scoped_preservation(self):
        merged,target=apply_patch(self.parent,{"unit_id":"item-2","text":"比对：文档差异定位，错位收敛90%。"},"错位收敛比例：90%")
        self.assertEqual(target,"item-2")
        self.assertEqual(merged.splitlines()[0:2],self.parent.splitlines()[0:2])
        self.assertEqual(merged.splitlines()[-1],self.parent.splitlines()[-1])
        self.assertIn("90%",merged)
    def test_missing_fact_rejected(self):
        with self.assertRaisesRegex(ValueError,"PATCH_FACT_OMITTED"):
            apply_patch(self.parent,{"unit_id":"item-2","text":"比对：改进差异定位。"},"90%")
    def test_no_whole_draft_or_wrong_label(self):
        with self.assertRaisesRegex(ValueError,"PATCH_TARGET"):
            apply_patch(self.parent,{"unit_id":"item-2","text":"比对：90%\n- 会话：新内容"},"90%")
        with self.assertRaisesRegex(ValueError,"PATCH_HEADING"):
            apply_patch(self.parent,{"unit_id":"item-2","text":"会话：90%"},"90%")
