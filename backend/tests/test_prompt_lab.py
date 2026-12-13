import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"eval"))
import prompt_lab

class PromptLabTest(unittest.TestCase):
    def test_direct_only_one_generation(self):
        with patch.object(prompt_lab,"call",return_value={"text":"改写正文"}) as call:
            self.assertEqual(prompt_lab.draft("direct",.7),"改写正文")
            self.assertEqual(call.call_count,1)
    def test_planned_passes_strategy_not_fact(self):
        with patch.object(prompt_lab,"call",side_effect=[{"plans":[{"strategy":"突出结果"}]},{"text":"候选"}]) as call:
            self.assertEqual(prompt_lab.draft("planned",.7),"候选")
            self.assertEqual(call.call_args.args[1]["note"],"策略不是事实来源")
    def test_unit_isolation(self):
        with patch.object(prompt_lab,"call",side_effect=lambda sys,p,t:{"text":p["source"]}) as call:
            self.assertEqual(prompt_lab.draft("per_unit",.7),prompt_lab.SOURCE)
            self.assertEqual(call.call_count,6)
    def test_revision_passes_initial(self):
        with patch.object(prompt_lab,"call",side_effect=[{"text":"稿一"},{"text":"稿二"}]) as call:
            self.assertEqual(prompt_lab.draft("revision",.7),"稿二")
            self.assertEqual(call.call_args.args[1]["previous"],"稿一")
    def test_empty_response_probe_retries_without_json_mode(self):
        empty={"message":{"content":""},"data":{},"finish_reason":"length"}
        valid={"message":{"content":"{\"text\":\"候选\"}"},"data":{},"finish_reason":"stop"}
        with patch.object(prompt_lab,"_post",side_effect=[empty,valid]) as call:
            result=prompt_lab.diagnostic_completion([],max_tokens=1024,temperature=0)
        self.assertIn("候选",result["message"]["content"])
        self.assertIn("response_format",call.call_args_list[0].args[0])
        self.assertNotIn("response_format",call.call_args_list[1].args[0])
        self.assertEqual(call.call_args_list[1].args[0]["max_tokens"],8192)
