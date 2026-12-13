import unittest
from rewrite_goals import units,validate_review,merge_approved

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
