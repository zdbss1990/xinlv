"""Isolated live writing experiment. No product state, no private resume."""
import argparse
import json
import time
from pathlib import Path
from rewrite_quality import SOURCE, REFERENCE, CASES, judge, settings, chat_completion, budget_messages
from model_service import _post, ModelServiceError
from rewrite_goals import units

TAGS, GOAL, _ = CASES["EVAL-02"]
STRATEGIES = ("direct", "planned", "per_unit", "revision")
SYSTEM = """你是资深技术简历编辑。根据原文写出能直接用于简历的专业成稿。
目标：突出已有成果、利用原文中已经明确的数字或结构化证据、展开已有技术细节与业务价值。
写作不是同义词替换；重新安排句子主干和技术因果关系，删去重复表达。没有已知数据不编造，不向用户提问。
保留事实、职责边界、技术名称；不要增加原文之外的业绩。保留六个条目与各自标题。
只返回 JSON 对象，text 字段为完整候选稿。"""
PLAN_SYSTEM = """根据每条原文分析已知问题、技术行动、交付结果与明确数字。为每条制定具体写作策略，
而不是复述原文。不要发明信息。返回 JSON 对象，plans 字段为策略数组。"""
POSITIVE = """# 项目经历
合同协作平台，面向企业文档业务；支持风险审查、问答、比对、修订及撤销，嵌入合作方系统。
- 审查闭环：将原本分散于文档和对话中的操作收敛到统一工作台，通过风险提示、文档摘录与问答联动，串联审查、追问、修订及撤销流程。
- 文档比对：构建双栏文档定位能力，采用段落匹配定位变更、字符级 Diff 识别文本差异，并以删除线和字体颜色回写渲染层；通过段落 ID、坐标、文本锚点三级回退处理坐标漂移，使批注可定位至具体段落。
- 流式会话：为解决会话切换时的消息丢失，以 Zustand 建立会话隔离的状态管理，并通过临时与正式 ID 映射维持消息归属；将 SSE 事件分别投射为过程、增量正文和结构化结果三类视图。
- 嵌入鉴权：形成可复用的宿主接入协议，借助 postMessage 握手由宿主监听并回传 Token，结合域名维度 CSP 配置及 Token 静默续期，使新增业务复用协议。
- 多租户主题：将新客户适配收敛为新增配置，通过域名注入和单一色种派生色板实现首屏无主题闪烁；统一封装色板派生、组件映射与切换时机。
- 双运行时：参与实现单仓双流水线交付，通过配置与特性开关管理两种构建形态的菜单、品牌、支付及埋点差异。"""

def diagnostic_completion(messages, *, max_tokens, temperature, json_output=True):
    """Lab only: identify empty/truncated responses, then try one alternate
    request with more output headroom and without enforced JSON mode."""
    last_error=None
    for attempt in range(2):
        payload={"messages":messages,"max_tokens":max_tokens if attempt==0 else max(8192,max_tokens),
                 "temperature":temperature if attempt==0 else max(.2,temperature)}
        if attempt==0 and json_output:
            payload["response_format"]={"type":"json_object"}
        try:
            result=_post(payload)
            content=result["message"].get("content")
            metadata={"attempt":attempt+1,"json_mode":attempt==0 and json_output,
                      "finish_reason":result.get("finish_reason"),"provider_model":result.get("model"),
                      "content_chars":len(content or "") if isinstance(content,str) else 0,
                      "reasoning_chars":len(result["message"].get("reasoning_content") or ""),
                      "reasoning_tokens":(result.get("data",{}).get("usage",{}).get("completion_tokens_details") or {}).get("reasoning_tokens"),
                      "usage":{k:v for k,v in result.get("data",{}).get("usage",{}).items() if k in {"prompt_tokens","completion_tokens","total_tokens"}}}
            print("LAB_RESPONSE_META="+json.dumps(metadata),flush=True)
            if result.get("finish_reason")=="length":
                raise ModelServiceError("MODEL_OUTPUT_TRUNCATED","incomplete lab response")
            if not isinstance(content,str) or not content.strip():
                raise ModelServiceError("MODEL_RESPONSE_EMPTY","empty lab response")
            content=content.strip()
            if content.startswith("```json") and content.endswith("```"):
                content=content[7:-3].strip()
            parsed=json.loads(content)
            if not isinstance(parsed,dict):raise ValueError("LAB_SCHEMA")
            return {**result,"message":{**result["message"],"content":json.dumps(parsed,ensure_ascii=False)}}
        except (ModelServiceError,ValueError) as error:
            last_error=error
            print("LAB_RESPONSE_FAILURE="+json.dumps({"attempt":attempt+1,"error":getattr(error,"code",type(error).__name__)}),flush=True)
    raise last_error

def call(system, payload, temperature, tokens=8192):
    messages=budget_messages([{"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],stage="prompt_lab",output_tokens=tokens)
    raw=json.loads(diagnostic_completion(messages,max_tokens=tokens,temperature=temperature,json_output=True)["message"]["content"])
    if not isinstance(raw,dict):raise ValueError("LAB_SCHEMA")
    return raw

def draft(strategy, temp, source=SOURCE):
    payload={"source":source,"goal":GOAL,"tags":TAGS}
    def write(data, prompt=SYSTEM):
        value=call(prompt,data,temp).get("text")
        if not isinstance(value,str) or not value.strip():raise ValueError("LAB_EMPTY")
        return value
    if strategy=="direct":return write(payload)
    if strategy=="planned":
        plan=call(PLAN_SYSTEM,payload,.2).get("plans")
        if not isinstance(plan,list) or not plan:raise ValueError("LAB_PLAN")
        return write({**payload,"writing_strategy":plan,"note":"策略不是事实来源"})
    if strategy=="per_unit":
        parsed=units(source)
        prefix="\n".join(source.splitlines()[:parsed[0]["start_line"]-1])
        result=[]
        for unit in parsed:
            result.append(write({"source":unit["text"],"goal":GOAL,"tags":TAGS},
              SYSTEM.replace("保留六个条目与各自标题","仅重写这一个条目，保留其标题和列表符号")))
        return "\n".join([prefix,*result])
    if strategy=="revision":
        initial=write(payload)
        return write({**payload,"previous":initial},
            SYSTEM+"\n先检查上一稿每条是否只是同义替换或重复。凡未完成目标的条目，放弃其句型，从原文事实重新构思；已达成目标的保留。")
    raise ValueError("LAB_STRATEGY")

def run(strategy,temp,repeats,output):
    records=[]
    output.parent.mkdir(parents=True,exist_ok=True)
    # Known poor and independently authored substantive control, calibrated before any claims.
    for kind, candidate in (("negative",SOURCE.replace("将风险提示","把风险提示")),("positive",POSITIVE)):
        try:
            verdict=judge(SOURCE,candidate,TAGS,None,None,GOAL,completion=diagnostic_completion)
            ok=(not verdict["substantive"] and verdict["goal"]<=60) if kind=="negative" else verdict["substantive"] and verdict["fact_pass"]
            records.append({"control":kind,"verdict":verdict,"passed":ok})
        except Exception as error:
            records.append({"control":kind,"passed":False,"error_code":getattr(error,"code",type(error).__name__)})
        print(json.dumps(records[-1],ensure_ascii=False),flush=True)
    calibrated=all(r["passed"] for r in records) and records[1].get("verdict",{}).get("goal",0)>records[0].get("verdict",{}).get("goal",100)
    for i in range(repeats):
        started=time.monotonic()
        rec={"strategy":strategy,"temperature":temp,"trial":i+1,"calibrated":calibrated}
        try:
            rec["candidate"]=draft(strategy,temp)
            rec["judge"]=judge(SOURCE,rec["candidate"],TAGS,None,None,GOAL,completion=diagnostic_completion)
            v=rec["judge"]
            rec["passed"]=bool(calibrated and v["substantive"] and v["fact_pass"] and v["goal"]>=85 and v["writing"]>=85)
        except Exception as error:
            rec.update(passed=False,error_code=getattr(error,"code",type(error).__name__))
        rec["elapsed_ms"]=int((time.monotonic()-started)*1000)
        records.append(rec)
        output.write_text(json.dumps(records,ensure_ascii=False,indent=2))
        # Only synthetic text in this isolated workflow, never provider credentials.
        print(json.dumps(rec,ensure_ascii=False),flush=True)
    passed=sum(r["passed"] for r in records if "trial" in r)
    print("LAB_RESULT="+json.dumps({"strategy":strategy,"temperature":temp,"passed":passed,"total":repeats,"calibrated":calibrated}),flush=True)
    return 0 if passed==repeats else 1

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--strategy",choices=STRATEGIES,required=True)
    p.add_argument("--temperature",type=float,default=.7)
    p.add_argument("--repeats",type=int,choices=range(1,6),default=2)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if not settings()["api_key"]:raise SystemExit("LIVE_MODEL_NOT_CONFIGURED")
    raise SystemExit(run(a.strategy,a.temperature,a.repeats,a.output))
