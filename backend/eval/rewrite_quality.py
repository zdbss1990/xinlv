"""Opt-in live quality benchmark. Synthetic reference data only; no private resume."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid
from unittest.mock import patch

ROOT=Path(os.getenv("XINGLV_EVAL_BACKEND",Path(__file__).resolve().parents[1])).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
from account_fixtures import TestClient
import app
if (ROOT/"model_service.py").is_file():
    from model_service import chat_completion, settings
else:
    from model_gateway import chat_completion, settings  # historical isolated baseline only
from context_engine import budget_messages

SOURCE="""# 项目经历
合同协作平台，面向企业文档业务；支持风险审查、问答、比对、修订及撤销，嵌入合作方系统。
- 审查闭环：将风险提示、文档摘录与问答联动，支持审查、追问、修订和撤销；原先需要在文档与对话间切换，现在统一在工作台完成。
- 文档比对：基于段落匹配和字符级 Diff 支持双栏定位，差异以删除线和字体颜色回写文档渲染层；采用段落 ID、坐标、文本锚点回退处理坐标漂移，使批注可定位到具体段落。
- 流式会话：基于 Zustand 按会话隔离消息状态，将 SSE 事件区分为过程、增量正文与结构化结果三类视图，以临时和正式 ID 映射解决会话切换丢失。
- 嵌入鉴权：基于 postMessage 实现宿主和被嵌页鉴权，按访问域名配置 CSP 和 Token 静默续期，宿主侧监听握手并回传 Token，新增业务复用协议。
- 多租户主题：服务端按访问域名注入配置，以单一色种生成色板，首屏无主题闪烁，新客户只需新增配置；将色板派生、组件主题映射与切换时机封装为统一接口。
- 双运行时：参与双形态构建，使用配置和特性开关隔离菜单、品牌、支付及埋点差异，实现单仓双流水线交付。"""
REFERENCE="""参考质量：将分散审查操作收敛到统一工作台；针对坐标漂移，用三级定位回退使双栏差异可定位；以会话级状态和 ID 映射解决切换丢失；将嵌入鉴权封装为可复用接入协议；通过域名注入与色板派生消除首屏闪烁；保留“参与”职责边界，明确单仓双流水线成果。不新增未确认数字。"""
# Anonymized database-platform fixture; no user/company/project identifiers.
DATABASE_SOURCE="""# 项目经历
数据库管理平台，提供自动调优、保护、备份及常规运维任务自动化，覆盖实例监管、快照对比与性能观测。
- 工程体系：使用 Webpack 统一构建配置，封装 Axios 和请求层，实现请求去重与统一异常处理。
- 大屏适配：将固定尺寸布局改为随屏适配，同一监控看板在不同分辨率终端完整呈现；利用 Three.js 实现 3D 地球。
- 迁移对比：基于 Monaco Editor 实现 SQL 级 Code Diff；使用 AntV G6 构建纵向拓扑，节点联动图表与表格。
- 公共组件：将 Menu、Table、自定义表头、分页和 Loading 抽象为公共组件，后续业务页面使用组合式开发。
- 性能观测：指标可切换、图表可拖拽排序并联动，表格数据可一键导出 Excel。
- 版本维护：承接登录注册、用户管理和内嵌文档窗口，主导后续迭代与改版。"""
DATABASE_REFERENCE="参考质量：将请求治理能力作为主句，再交代工程机制；突出跨分辨率同一看板交付；迁移对比把 SQL 差异、拓扑及数据联动组织成同一能力；组件抽象以组合式开发为成果；性能观测体现交互和数据交付；保留版本维护职责与主导边界。不新增数字或技术。"
CASES={
 "EVAL-01":(["highlight_results"],"突出成果",None),
 "EVAL-02":(["highlight_results","quantify","detailed"],"基于已有事实优化整个项目",None),
 "EVAL-03":(["rephrase"],"换一种专业表达",None),
 "EVAL-04":(["concise"],"更简洁",None),
 "EVAL-05":(["highlight_results","quantify","detailed"],"突出成果","补充"),
 "EVAL-06":(["highlight_results"],"突出成果","局部"),
 "EVAL-07":(["quantify"],"补充量化依据，但没有新的数据","跳过"),
 "EVAL-09":(["highlight_results","quantify","detailed"],"基于已有事实优化整个项目",None),
 "EVAL-08":(["highlight_results","detailed"],"突出成果并详细描述","多轮"),
}
FACT="文档比对错位收敛比例：90%"
def headers():return {"Idempotency-Key":str(uuid.uuid4())}

def generate(client,session,source,section, tags,text,parent=None,fact=None):
    payload={"source_id":source,"section_id":section,"version":0,"shortcut_ids":tags,"text":text,"confirmed":True}
    if parent:payload["parent_suggestion"]=parent
    if fact:payload["confirmed_fact"]=fact
    start=time.monotonic()
    r=client.post(f"/api/rewrite/{session}/runs",json=payload,headers=headers())
    r.raise_for_status(); run=r.json()["run_id"]
    state=client.get(f"/api/rewrite/{session}/runs/{run}").json()
    reply=client.get(f"/api/rewrite/{session}/suggestions/{run}")
    messages=client.get(f"/api/chat/{session}/messages").json()
    message=next((m for m in messages if m.get("suggestion_id")==run),{})
    diagnostics=client.get(f"/api/rewrite/{session}/runs/{run}/diagnostics").json()
    return {"run":run,"state":state,"candidate":reply.json().get("proposed","") if reply.is_success else "",
            "suggestion_state":reply.json().get("state") if reply.is_success else None,
            "evaluation":message.get("evaluation"),"findings":message.get("review_findings"),
            "elapsed_ms":int((time.monotonic()-start)*1000),"diagnostics":diagnostics}

def judge(source,candidate,tags,fact,previous,goal, *, completion=None):
    if not candidate:return {"goal":0,"writing":0,"fact_pass":False,"substantive":False,"reason":"no candidate"}
    prompt="独立质量评测，不是业务发布门禁。先比较原文与候选每个条目，说明具体信息组织、主句、因果关系和成果呈现的变化。只有连接词/同义词变化、照抄、重复、无依据扩写均不能算完成写作目标；事实保留不是优化价值。逐个评价选中标签；缺数字本身不扣分，原文已有量化事实准确保留即满足量化目标；缺少新的业务统计不得降低任一标签分数，也不要求将中文数量转成阿拉伯数字。详细只需清晰阐释已有机制，不要求新增事实。输出 JSON：goal(0-100，各适用目标最低分)、writing(0-100)、fact_pass(boolean)、reason(具体差异与不足)、substantive(boolean，是否存在与目标相符的实质表达改善)。对照参考，不要求逐字匹配。不按改写率评分。局部任务仅评目标及其他内容保留。仅轻度措辞变化的成果/详细/换说法目标不得超过60分。"
    messages=budget_messages([{"role":"system","content":prompt},{"role":"user","content":json.dumps({"source":source,"candidate":candidate,"reference":DATABASE_REFERENCE if "迁移对比" in source else REFERENCE,"tags":tags,"goal":goal,"confirmed_fact":fact,"previous":previous},ensure_ascii=False)}],stage="quality_judge",output_tokens=8192)
    response=(completion or chat_completion)(messages,max_tokens=8192,temperature=0,json_output=True)
    result=json.loads(response["message"]["content"])
    if type(result.get("substantive")) is not bool or type(result.get("fact_pass")) is not bool or any(type(result.get(k)) not in (int,float) or not 0<=result[k]<=100 for k in ("goal","writing")):
        raise ValueError("INVALID_JUDGE")
    return result

def unchanged_other(parent,child):
    def keyed(text):
        import re
        return {m[1]:line.strip() for line in text.splitlines() if (m:=re.match(r"^\s*[-•*]\s*([^：:]+)[：:]",line))}
    a,b=keyed(parent),keyed(child)
    return len(a)>=3 and a.keys()==b.keys() and all(a[k]==b[k] for k in a if k!="文档比对")

def trial(case):
    tags,text,mode=CASES[case]
    source_text=DATABASE_SOURCE if case=="EVAL-09" else SOURCE
    session="quality-"+uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as temp, patch.object(app,"DATABASE",str(Path(temp)/"eval.sqlite")),TestClient(app.app) as client:
        uploaded=client.post(f"/api/uploads?session_id={session}",files={"file":("synthetic.md",source_text.encode(),"text/markdown")},headers=headers())
        uploaded.raise_for_status();source=uploaded.json()["id"]
        sections=client.get(f"/api/rewrite/{session}/sources/{source}").json()["sections"]
        section=next(s for s in sections if ("迁移对比" if case=="EVAL-09" else "文档比对") in s["text"])
        first=generate(client,session,source,section["id"],tags,text)
        last=first;fact=None;previous=None;skip_status="not_requested"
        if mode and first["candidate"]:
            previous=first["candidate"]
            if mode=="补充":
                fact=FACT
                last=generate(client,session,source,section["id"],tags,"仅补充该问题涉及的事实，保留其他成稿。",first["run"],fact)
            elif mode=="局部":
                last=generate(client,session,source,section["id"],tags,"只修改文档比对条目，其他原样保留",first["run"])
            elif mode=="跳过":
                gaps=(first.get("evaluation") or {}).get("source_gaps",[])
                if gaps:
                    r=client.post(f"/api/rewrite/{session}/suggestions/{first['run']}/questions",json={"question":gaps[0]},headers=headers())
                    skip_status="passed" if r.is_success and gaps[0] in r.json().get("skipped",[]) else "failed"
                    last=generate(client,session,source,section["id"],tags,"按已知事实继续，不补充未知数据",first["run"])
                    if gaps[0] in (last.get("evaluation") or {}).get("source_gaps",[]):skip_status="failed"
                else:skip_status="not_needed"
            else:
                fact=FACT
                second=generate(client,session,source,section["id"],tags,"仅补充该问题涉及的事实，保留其他成稿。",first["run"],fact)
                last=generate(client,session,source,section["id"],tags,"只修改文档比对条目，保留90%事实和其他条目",second["run"]) if second["candidate"] else second
                previous=second["candidate"] or previous
        verdict=judge(section["text"],last["candidate"],[] if mode in ("补充","局部","多轮") else tags,fact,previous,mode or text)
        checks={"confirmed_number":None if not fact else "90%" in last["candidate"].replace("％","%"),
                "other_units_unchanged":unchanged_other(previous or "",last["candidate"]) if mode in ("补充","局部","多轮") else None,
                "skip":skip_status,"apply":False}
        checks["terminal_reason"]=last["state"].get("reason")
        if os.getenv("XINGLV_REWRITE_FACT_WORKFLOW")=="1" and case in ("EVAL-02","EVAL-09"):
            checks["fact_subgraph_executed"]=any(a.get("fact_workflow") for a in first.get("diagnostics",{}).get("attempts",[]))
        checks["suggestion_state"]=last["suggestion_state"]
        if last["suggestion_state"]=="pending":
            r=client.post(f"/api/rewrite/{session}/suggestions/{last['run']}/commands",json={"action":"apply","expected_version":0},headers=headers())
            checks["apply"]=r.is_success
            checks["apply_status"]=r.status_code
        passed=bool(checks.get("fact_subgraph_executed",True) and verdict["fact_pass"] and verdict["substantive"] and verdict["goal"]>=85 and verdict["writing"]>=85 and checks["apply"] and checks["confirmed_number"] is not False and checks["other_units_unchanged"] is not False and skip_status!="failed")
        return {"case":case,"first":first,"last":last,"judge":verdict,"checks":checks,"passed":passed}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--case",choices=CASES,required=True)
    parser.add_argument("--repeats",type=int,default=10)
    parser.add_argument("--output",required=True)
    parser.add_argument("--temperature",type=float,choices=[.3,.5,.7,.9])
    parser.add_argument("--calibrate",action="store_true")
    args=parser.parse_args()
    if not settings()["api_key"]:raise SystemExit("LIVE_MODEL_NOT_CONFIGURED")
    if not 1<=args.repeats<=10:raise SystemExit("REPEATS_OUT_OF_RANGE")
    if args.temperature is not None:
        os.environ["XINGLV_REWRITE_GENERATE_TEMPERATURE"]=str(args.temperature)
    if args.calibrate:
        negative=SOURCE.replace("将风险提示","把风险提示").replace("采用段落","使用段落")
        verdict=judge(SOURCE,negative,CASES["EVAL-02"][0],None,None,"突出成果、量化依据、写得更详细")
        print("NEGATIVE_CONTROL="+json.dumps(verdict,ensure_ascii=False),flush=True)
        if verdict["substantive"] or verdict["goal"]>60:
            raise SystemExit("JUDGE_CALIBRATION_FAILED")
    records=[]
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    for i in range(args.repeats):
        try:
            result=trial(args.case)
        except Exception as error:
            # No exception text, URL, credentials or private user data in stdout.
            result={"case":args.case,"passed":False,"error_type":type(error).__name__,"error_code":getattr(error,"code",None)}
        result["trial"]=i+1
        records.append(result)
        output.write_text(json.dumps(records,ensure_ascii=False,indent=2))
        print(json.dumps({"case":args.case,"trial":i+1,"passed":result["passed"],"judge":result.get("judge"),"checks":result.get("checks"),"error_type":result.get("error_type"),"error_code":result.get("error_code"),"temperature":args.temperature},ensure_ascii=False),flush=True)
    print("QUALITY_RESULT="+json.dumps({"case":args.case,"passed":sum(r["passed"] for r in records),"total":len(records)}),flush=True)
    return 0 if sum(r["passed"] for r in records)/len(records)>=.9 else 1

if __name__=="__main__":sys.exit(main())
