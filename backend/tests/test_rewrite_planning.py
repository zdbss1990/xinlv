import unittest
from unittest.mock import patch
import json
from rewrite_planning import plan

class PlanningTest(unittest.TestCase):
    @patch("rewrite_planning.settings",return_value={"api_key":"test"})
    @patch("rewrite_planning.chat_completion")
    def test_grounded_strategy_only(self, model, _):
        model.return_value={"message":{"content":json.dumps({"plans":[{"id":"item-1","evidence":["解决消息丢失"],"strategy":"先写结果再说明映射"},{"id":"item-2","evidence":["虚构指标"],"strategy":"不应保留"}]})}}
        source="- 会话：解决消息丢失\n- 鉴权：复用协议"
        result=plan(source,["highlight_results","detailed"],"突出成果",[])
        self.assertEqual([r["id"] for r in result],["item-1"])
        sent=model.call_args.args[0]
        self.assertIn("highlight_results",sent[1]["content"])
        self.assertIn("detailed",sent[1]["content"])

    @patch("rewrite_planning.settings",return_value={"api_key":""})
    @patch("rewrite_planning.chat_completion")
    def test_no_model_no_fake_plan(self, model, _):
        self.assertIsNone(plan("原文",[],"改写",[]))
        model.assert_not_called()

    def test_incomplete_goal_review_cannot_pass(self):
        from rewrite_policy import semantic_review
        raw={"fact_status":"consistent","goal_status":"met","feedback":[],"source_gaps":["覆盖多少客户？"],
             "unit_reviews":[{"id":"item-1","status":"met","reason":"事实一致","candidate_quote":"交付流程",
                              "goal_reviews":{"highlight_results":{"status":"met","reason":"结果优先"}}}]}
        with patch("model_service.chat_completion",return_value={"message":{"content":json.dumps(raw)}}):
            review=semantic_review("- 完成流程","- 交付流程","突出成果且详细",["highlight_results","detailed"])
        self.assertEqual(review["goal_status"],"revise")
        self.assertEqual(review["source_gaps"],[])

    def test_rephrase_only_uses_direct_contract(self):
        from rewrite_policy import plan_instruction
        prompt=plan_instruction(["rephrase"],"换个说法")
        self.assertIn("不是突出成果或扩写",prompt)
        self.assertIn("不能沿用原句再追加同义总结",prompt)
