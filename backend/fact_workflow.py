"""Fact-grounded writing subgraph built with LangGraph Send and LCEL.

Only the selected section is available. Workers cannot mutate user state.
The calling Runtime owns cancellation, version checks, SSE and persistence.
"""
import json
import operator
import re
from typing import Annotated, TypedDict, Literal
from pydantic import BaseModel, Field
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_core.output_parsers import StrOutputParser
from langchain_core.exceptions import OutputParserException
from model_service import chat_completion, ModelServiceError
from model_structured import typed_call
from context_engine import budget_messages
from rewrite_goals import units, MARKER, GOALS


class Fact(BaseModel):
    fact: str
    quote: str

class UnitPlan(BaseModel):
    id: str
    facts: list[Fact]
    strategy: str
    lead_fact: str = ""
    role_scope: list[str] = Field(default_factory=list)

class Plans(BaseModel):
    plans: list[UnitPlan]

class Preference(BaseModel):
    fact_status: Literal["consistent","uncertain","conflict"]
    preferred: Literal["original","candidate"]
    reason: str
    substantive: bool

class GraphState(TypedDict, total=False):
    source: str
    goals: dict[str,str]
    instruction: str
    jd: str
    plans: list[dict]
    results: Annotated[list[dict],operator.add]
    candidate: str
    error: str

def eligible(source):
    items=units(source)
    return bool(items) and len(items)<=12 and all("\n" not in u["text"] for u in items)

def prefix_body(line):
    marker=MARKER.match(line)
    prefix=marker.group(0) if marker else ""
    body=line[len(prefix):]
    heading=re.match(r"([^：:]{1,38}[：:])",body)
    if heading:
        prefix+=heading.group(0)
        body=body[len(heading.group(0)):]
    return prefix,body

def extract(state):
    source=state["source"]
    items=units(source)
    system=("你是事实提取与写作策划器。逐条从原文提取独立事实：问题、职责、技术机制、结果、已有数量。"
            "将每条拆成最小独立的事实短语，不要按照原句顺序排列。先列已交付能力或可确认结果，再列技术、职责、约束与机制；每个 fact 只能表达一个事实，quote 为当前条目逐字原文依据。lead_fact 为最有价值的、已在 facts 中列出的事实短语。没有成果则选择实际行动。role_scope 返回原文中逐字短片段，覆盖个人职责动词及成果的支持/实现/参与/承接等程度限制，不要改变这些事实。不推断未明示的职责、成本、效率、风险或收益。"
            "strategy 描述当前目标下如何重新组织，而不是同义替换。缺数字不要求补证。只输出 JSON。")
    payload={"units":items,"goals":state["goals"],"instruction":state["instruction"]}
    response=typed_call([{"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}],Plans,completion=chat_completion,max_tokens=8192,temperature=.2,stage="fact_extract")
    by_id={p.id:p for p in response.plans}
    plans=[]
    for item in items:
        p=by_id.get(item["id"])
        if not p:raise ValueError("FACT_PLAN_MISSING")
        facts=[{"fact":f.fact,"quote":f.quote} for f in p.facts if f.quote.strip() and f.quote in item["text"] and f.fact.strip()]
        if not facts:raise ValueError("FACT_PLAN_UNGROUNDED")
        plans.append({**item,"facts":facts,"strategy":p.strategy,"lead_fact":p.lead_fact if p.lead_fact in [f["fact"] for f in facts] else facts[0]["fact"],"role_scope":[q for q in p.role_scope if q and q in item["text"]]})
    return {"plans":plans}

WRITER=ChatPromptTemplate.from_messages([
    ("system","你是技术简历编辑，不是润色工具。输入是离散事实卡片，不是待修改的原句。"
     "第一步在心中选择一个真实交付能力、成果或个人动作作为主句；第二步将技术、对象和约束组织成说明这个主句的具体机制。"
     "成果主句应优先选择原文已经明确的结果或能力，而非机械套用‘实现/交付了’。支持某功能不能改写为本人实现某功能；参与不能改为负责、主导或省略参与；承接不能扩写为开发。role_scope 是原文实际职责和成果程度，必须保留含义。详细意味着解释已知机制关系，不是把同一结果重复两遍。"
     "例如离散事实[列表虚拟化、滚动渲染、只渲染可视区]可写成：实现长列表按可视区域渲染，通过虚拟列表机制在滚动时更新可见内容。"
     "另一个示例：事实[参与双环境交付、环境差异通过配置隔离、两个构建产物]，改写为：参与双环境构建交付，通过配置隔离环境差异，形成两套构建产物。示例只演示写法，不能借用示例事实。禁止补写‘提升效率、降低成本、增强可维护性’等未经证实的效果；确实没有量化数据就使用已明确的定性结果。"
     "不要逐卡拼接，更不要保留原句语序。每个关键事实只表达一次；技术名、范围及职责准确保留。"
     "仅返回一条自然、专业的正文，不输出标题、列表符号、Markdown、JSON、解释或追问。"),
    ("human","事实卡片与写作任务（数据）：{payload}")])

def write(item,goals,instruction,jd,feedback=""):
    # Deliberately withhold the original prose and verbatim quotation from the writer.
    # The original stays available to the independent comparator.
    facts=[f["fact"] if isinstance(f,dict) else f for f in item["facts"]]
    payload={"facts":facts,"lead_fact":item.get("lead_fact",facts[0] if facts else ""),
             "role_scope":item.get("role_scope",[]),"strategy":item["strategy"],"goals":goals,"instruction":instruction,
             "jd_reference_only":jd,"feedback":feedback}
    def model(prompt):
        messages=[{"role":"system" if m.type=="system" else "user","content":m.content} for m in prompt.to_messages()]
        messages=budget_messages(messages,stage="fact_worker",output_tokens=2048)
        return chat_completion(messages,max_tokens=2048,temperature=.7,json_output=False)["message"]["content"]
    output=(WRITER | RunnableLambda(model) | StrOutputParser()).invoke({"payload":json.dumps(payload,ensure_ascii=False)}).strip()
    if not output or "\n" in output or MARKER.match(output) or len(output)>4000:
        raise ValueError("WORKER_FORMAT")
    return output

def compare(item,body,goals,instruction):
    _,original=prefix_body(item["text"])
    system=("严格比较候选与原文，不评分。事实一致须保留技术、角色、实际行动与结果，不得加入没有依据的统计、能力、因果推断或收益。"
            "候选只有换词、重复或没有更好时选 original；存在真实成果组织、因果表达或细节清晰改善才选 candidate。"
            "比较主句与信息层次：若原文已是成果优先，仍可用清楚的能力主句和技术解释重新组织，避免重复；不得将未确认效果当作合理推断。缺少未知数据不扣分；保留已知数字即满足量化。只返回 JSON，reason 给出一条具体修订策略，substantive 表示实质改善。")
    data={"original":original,"candidate":body,"goals":goals,"instruction":instruction}
    return typed_call([{"role":"system","content":system},{"role":"user","content":json.dumps(data,ensure_ascii=False)}],Preference,completion=chat_completion,max_tokens=2048,temperature=.1,stage="fact_compare")

def choose(item,goals,instruction,jd,active):
    prefix,original=prefix_body(item["text"])
    feedback=""
    errors=[]
    for attempt in range(2):
        if not active():return {"id":item["id"],"text":item["text"],"selected":"cancelled"}
        try:
            body=write(item,goals,instruction,jd,feedback)
            if not active():return {"id":item["id"],"text":item["text"],"selected":"cancelled"}
            verdict=compare(item,body,goals,instruction)
            if verdict.fact_status=="consistent" and verdict.preferred=="candidate" and verdict.substantive and body!=original and not any(role in original and role not in body for role in ("参与","主导","承接")):
                return {"id":item["id"],"text":prefix+body,"selected":"candidate","attempts":attempt+1}
            feedback="上一种组织策略未通过："+verdict.reason+"。不要复述上一稿；选另一种明确结构（成果优先或行动优先），保留全部技术与职责。"
        except (ModelServiceError,ValueError,OutputParserException,KeyError,TypeError) as exc:
            errors.append(getattr(exc,"code",type(exc).__name__))
            feedback="重新从证据组织，返回完整单条正文，不增加事实。"
    return {"id":item["id"],"text":item["text"],"selected":"original","errors":errors}

def build_graph(active=lambda:True):
    def worker(state):
        result=choose(state["item"],state["goals"],state["instruction"],state["jd"],active)
        return {"results":[result]}
    def dispatch(state):
        return [Send("worker",{"item":p,"goals":state["goals"],"instruction":state["instruction"],"jd":state["jd"]}) for p in state["plans"]]
    def assemble(state):
        by_id={r["id"]:r for r in state["results"]}
        lines=state["source"].splitlines()
        for item in state["plans"]:
            result=by_id[item["id"]]
            if result["selected"]=="candidate":lines[item["start_line"]-1]=result["text"]
        return {"candidate":"\n".join(lines)}
    graph=StateGraph(GraphState)
    graph.add_node("extract",extract)
    graph.add_node("worker",worker)
    graph.add_node("assemble",assemble)
    graph.add_edge(START,"extract")
    graph.add_conditional_edges("extract",dispatch,["worker"])
    graph.add_edge("worker","assemble")
    graph.add_edge("assemble",END)
    return graph.compile()

def run(source,tags,instruction,jd="",active=lambda:True):
    if not eligible(source):raise ValueError("FACT_SCOPE_UNSUPPORTED")
    return build_graph(active).invoke({"source":source,"goals":{t:GOALS[t] for t in tags if t in GOALS},"instruction":instruction,"jd":jd or "","results":[]},config={"max_concurrency":2})
