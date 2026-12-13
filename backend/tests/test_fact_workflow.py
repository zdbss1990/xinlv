import unittest
from unittest.mock import patch
import fact_workflow as f

SOURCE="项目介绍\n- 审查：统一工作台。\n- 比对：三级回退。"
PLANS=[{"id":"item-1","start_line":2,"text":"- 审查：统一工作台。","facts":["统一工作台"],"strategy":"结果前置"},{"id":"item-2","start_line":3,"text":"- 比对：三级回退。","facts":["三级回退"],"strategy":"方案前置"}]
class FactWorkflowTest(unittest.TestCase):
    def test_send_and_reducer_preserve_order_and_original_failed_item(self):
        def choose(item,*args):
            return {"id":item["id"],"selected":"candidate" if item["id"]=="item-1" else "original","text":"- 审查：统一工作台流程。" if item["id"]=="item-1" else item["text"]}
        with patch.object(f,"extract",return_value={"plans":PLANS}),patch.object(f,"choose",side_effect=choose):
            out=f.run(SOURCE,["highlight_results"],"突出成果")
        self.assertEqual(out["candidate"],"项目介绍\n- 审查：统一工作台流程。\n- 比对：三级回退。")
        self.assertEqual(len(out["results"]),2)
    def test_unsafe_candidate_retains_original_after_bounded_retry(self):
        bad=f.Preference(fact_status="conflict",preferred="candidate",reason="无证据",substantive=True)
        with patch.object(f,"write",return_value="效率提升99%") as write,patch.object(f,"compare",return_value=bad):
            out=f.choose(PLANS[0],{},"","",lambda:True)
        self.assertEqual(out["text"],PLANS[0]["text"])
        self.assertEqual(write.call_count,2)
    def test_writer_receives_fact_cards_without_original_prose_or_quotes(self):
        item={"text":"- 交付：原文完整句子。","facts":[{"fact":"统一入口","quote":"原文完整句子"}],"strategy":"成果优先","lead_fact":"统一入口"}
        with patch.object(f,"chat_completion",return_value={"message":{"content":"交付统一入口能力。"}}) as model:
            self.assertEqual(f.write(item,{"highlight_results":"突出成果"},"改写",""),"交付统一入口能力。")
            messages=model.call_args.args[0]
            self.assertIn("统一入口",messages[-1]["content"])
            self.assertNotIn("原文完整句子",messages[-1]["content"])

    def test_cancel_does_not_call_model(self):
        with patch.object(f,"write") as write:
            self.assertEqual(f.choose(PLANS[0],{},"","",lambda:False)["selected"],"cancelled")
        write.assert_not_called()
    def test_format_and_source_boundaries(self):
        self.assertFalse(f.eligible("- 审查：统一\n工作台"))
        self.assertEqual(f.prefix_body("- 审查：统一工作台。"),("- 审查：","统一工作台。"))
    def test_evidence_source_must_match(self):
        plans=f.Plans(plans=[f.UnitPlan(id="item-1",facts=[f.Fact(fact="虚构",quote="不存在")],strategy="结果"),f.UnitPlan(id="item-2",facts=[f.Fact(fact="三级回退",quote="三级回退")],strategy="结果")])
        with patch.object(f,"typed_call",return_value=plans),self.assertRaisesRegex(ValueError,"FACT_PLAN_UNGROUNDED"):
            f.extract({"source":SOURCE,"goals":{},"instruction":""})

class FactWorkflowIntegration(unittest.TestCase):
    def test_opt_in_run_persists_selected_final_not_failed_worker(self):
        import os,tempfile,uuid
        from account_fixtures import TestClient
        import app
        def key():return {"Idempotency-Key":uuid.uuid4().hex}
        with tempfile.TemporaryDirectory() as temp,patch.object(app,"DATABASE",os.path.join(temp,"eval.sqlite")),patch.dict(os.environ,{"XINGLV_REWRITE_POLICY":"evaluated","XINGLV_REWRITE_FACT_WORKFLOW":"1"}),patch("fact_workflow.run") as run,patch("rewrite_policy.semantic_review",return_value={"fact_status":"consistent","goal_status":"met","feedback":[],"unit_reviews":[]}),TestClient(app.app) as client:
            source=client.post("/api/uploads?session_id=s",files={"file":("resume.md",SOURCE.encode(),"text/markdown")},headers=key()).json()["id"]
            section=client.get(f"/api/rewrite/s/sources/{source}").json()["sections"][0]
            def prepare(original,*args):
                plans=f.units(original)
                candidate=original.replace("统一工作台","将工作统一到工作台")
                return {"candidate":candidate,"plans":plans,"results":[{"id":p["id"],"selected":"candidate" if i==0 else "original"} for i,p in enumerate(plans)]}
            run.side_effect=prepare
            response=client.post("/api/rewrite/s/runs",json={"source_id":source,"section_id":section["id"],"version":0,"shortcut_ids":["highlight_results"],"text":"突出成果","confirmed":True},headers=key())
            self.assertEqual(response.status_code,202,response.text)
            run.assert_called_once()
            rid=response.json()["run_id"]
            suggestion=client.get(f"/api/rewrite/s/suggestions/{rid}").json()
            self.assertIn("将工作统一到工作台",suggestion["proposed"])
            self.assertIn("三级回退",suggestion["proposed"])
