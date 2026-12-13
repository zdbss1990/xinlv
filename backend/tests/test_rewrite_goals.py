import unittest
from rewrite_goals import units,validate_review,merge_approved,rephrase_copy_feedback

class GoalTest(unittest.TestCase):
    def test_partial_goal_coverage(self):
        source="- 审查：实现审查流程\n- 比对：支持双栏\n- 鉴权：接入 Token"
        candidate="- 审查：构建审查流程\n- 比对：支持双栏\n- 鉴权：接入 Token"
        raw={"unit_reviews":[{"id":"item-1","status":"met","reason":"重新组织","candidate_quote":"构建审查流程"}]}
        rows,feedback=validate_review(source,candidate,["highlight_results","quantify","detailed"],raw)
        self.assertEqual([r["status"] for r in rows],["met","revise","revise"])
        self.assertEqual(len(feedback),2)
    def test_rephrase_cannot_retain(self):
        rows,_=validate_review("- 负责页面","- 负责页面",["rephrase"],{"unit_reviews":[{"id":"item-1","status":"retain","reason":"原文很好","candidate_quote":"负责页面"}]})
        self.assertEqual(rows[0]["status"],"revise")
    def test_merge_only_stable_labeled_units(self):
        old="- 审查：构建流程\n- 比对：支持双栏"
        new="- 审查：实现流程\n- 比对：实现双栏定位"
        self.assertEqual(merge_approved(old,new,[{"status":"met","candidate_quote":"构建流程"}]),"- 审查：构建流程\n- 比对：实现双栏定位")

    def test_copied_item_cannot_be_marked_improved(self):
        source="- 审查：统一工作台。\n- 比对：三级回退。"
        rows,_=validate_review(source,source,["highlight_results"],{"unit_reviews":[{"id":"item-1","status":"met","reason":"改善","candidate_quote":"统一工作台"},{"id":"item-2","status":"met","reason":"改善","candidate_quote":"三级回退"}]})
        self.assertEqual([r["status"] for r in rows],["revise","revise"])
    def test_cross_item_quote_is_not_evidence(self):
        source="- 审查：统一工作台。\n- 比对：三级回退。"
        candidate=source.replace("统一工作台","操作集中到工作台")
        rows,_=validate_review(source,candidate,["highlight_results"],{"unit_reviews":[{"id":"item-1","status":"met","reason":"改善","candidate_quote":"三级回退"}]})
        self.assertEqual(rows[0]["status"],"revise")

    def test_rephrase_rejects_appended_original_but_accepts_new_structure(self):
        original="公司 · 前端开发工程师\n- 大屏：将固定尺寸布局重构为随屏适配方案，同一套监控看板在不同分辨率运维终端完整呈现。"
        copied=original+"，实现跨终端完整呈现的效果。"
        self.assertTrue(rephrase_copy_feedback(original,copied))
        revised="公司 · 前端开发工程师\n- 大屏：同一套监控看板可在不同分辨率运维终端完整呈现，原有固定尺寸布局已改为随屏适配方案。"
        self.assertEqual(rephrase_copy_feedback(original,revised),[])
    def test_rephrase_preserves_header_but_not_unchanged_intro(self):
        intro="面向企业文档业务的平台提供风险审查、智能问答与合同比对等能力。"
        original="公司 · 前端开发工程师\n"+intro+"\n- 鉴权：实现宿主接入。"
        revised="公司 · 前端开发工程师\n"+intro+"\n- 鉴权：宿主接入能力已实现。"
        self.assertTrue(any("项目介绍" in f for f in rephrase_copy_feedback(original,revised)))

    def test_concise_labels_and_whitespace_do_not_count_as_reduction(self):
        from rewrite_goals import units,concise_length
        source="| 多级权限：针对六类角色，按照组\n织层级实现筛选。\n| 微前端：接入子应用。"
        self.assertEqual(len(units(source,include_labels=True)),2)
        self.assertIn("织层级",units(source,include_labels=True)[0]["text"])
        self.assertEqual(concise_length(source),concise_length(source.replace("\n","").replace("，"," ")))
        self.assertLess(concise_length("多级权限：按组织层级筛选六类角色。"),concise_length(source))
