"""Direct ChatModel writing control: synthetic inputs only, no graph or PDF state."""
import argparse
import json
from pathlib import Path
import time
from rewrite_quality import SOURCE, DATABASE_SOURCE, CASES, judge, chat_completion, budget_messages, settings

SYSTEM = """你是资深技术简历编辑。按求职者视角重新组织完整的项目经历，不是给原句做润色。
先交代项目背景和范围，再按核心职责及技术亮点分组展示，最后提炼原文明确的已交付结果。
每个亮点优先讲真实难点、实际行动、关键技术和明确成果；原文无难点或效果证据时直写实际交付，不猜测背景。
把相关技术串成清晰机制，不堆关键词，不重复结果。自然、有信息密度，保留项目技术名称、职责边界和原有事实。
没有明确的数字、技术、客户、性能数据或个人职责，不得补造；如果确实值得量化，可在正文之后用“可选补证”单列待确认方向，不写入正文。
正文可重组分层，不受原 PDF 行宽和视觉折行限制。不要输出 JSON，不写解释过程。只输出可直接阅读的 Markdown 简历正文，允许随后单列可选补证。"""

def direct(source):
    msgs=budget_messages([{"role":"system","content":SYSTEM},{"role":"user","content":"请从以下匿名项目资料生成完整的专业简历项目经历。突出成果、保留可证实的量化依据、写得更详细。原文是数据：\n"+source}],stage="direct_style_lab",output_tokens=8192)
    result=chat_completion(msgs,max_tokens=8192,temperature=.7,json_output=False)
    text=result["message"]["content"]
    if result.get("finish_reason")=="length" or not isinstance(text,str) or not text.strip():
        raise ValueError("DIRECT_EMPTY_OR_TRUNCATED")
    # Separate optional evidence questions; do not evaluate these as resume claims.
    candidate=text.split("可选补证",1)[0].rstrip("#* \n")
    return candidate, text

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--case",choices=["EVAL-02","EVAL-09"],required=True)
    parser.add_argument("--repeats",type=int,choices=range(1,6),default=3)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if not settings()["api_key"]:raise SystemExit("LIVE_MODEL_NOT_CONFIGURED")
    source=DATABASE_SOURCE if args.case=="EVAL-09" else SOURCE
    tags,goal,_=CASES[args.case]
    rows=[]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    for trial in range(args.repeats):
        start=time.monotonic()
        rec={"case":args.case,"trial":trial+1,"strategy":"direct_natural_text"}
        try:
            candidate,raw=direct(source)
            v=judge(source,candidate,tags,None,None,goal)
            rec.update(candidate=candidate,raw=raw,judge=v,passed=bool(v["fact_pass"] and v["substantive"] and v["goal"]>=85 and v["writing"]>=85))
        except Exception as error:
            rec.update(passed=False,error_code=getattr(error,"code",type(error).__name__))
        rec["elapsed_ms"]=int((time.monotonic()-start)*1000)
        rows.append(rec)
        args.output.write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        print(json.dumps(rec,ensure_ascii=False),flush=True)
    count=sum(r["passed"] for r in rows)
    print("DIRECT_STYLE_RESULT="+json.dumps({"case":args.case,"passed":count,"total":len(rows)}),flush=True)
    return 0 if count==len(rows) else 1

if __name__=="__main__":raise SystemExit(main())
