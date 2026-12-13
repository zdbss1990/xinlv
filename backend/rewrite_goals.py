"""Goal contracts and logical list-unit review, not edit-distance thresholds."""
import re

GOALS = {
 "concise":"去除重复，保留事实；已经简洁的条目可保留",
 "highlight_results":"每个有成果的条目重组问题、方案、定性或定量结果；无新增数据也要改善表达",
 "quantify":"提取已有数字和证据；缺数字不阻断，禁止猜测",
 "detailed":"展开每个可扩展条目已有技术、职责及业务价值；不虚构细节",
 "rephrase":"整个可编辑正文换一种实质表达；固定信息保留，不能仅换标点或连接词",
 "emphasize_contribution":"突出每个有关个人职责的条目；不扩大角色",
 "tailor_to_job":"调整各相关条目与 JD 的能力重点；JD 不是经历证据",
}
MARKER=re.compile(r"^\s*(?:[-*]\s+|[•●▪·◦‣○■□]\s*|\d+[.、)）．]\s*)")

def concise_length(text):
    # Whitespace and punctuation are not substantive reductions.
    return len(re.sub(r"[^\w]", "", text))

def units(source, *, include_labels=False):
    result=[]
    active=False
    for index,line in enumerate(source.splitlines(),1):
        if include_labels and re.match(r"^(?:技术栈|公司(?:名称)?|岗位(?:名称)?|职位|工作时间|任职时间|项目名称)[:：]",line.strip()):
            active=False
            continue
        if MARKER.match(line) or (include_labels and re.match(r"^(?:[|｜丨I]\s*)?[\w +／/（）()-]{1,30}[:：]\s*\S",line.strip()) and not re.match(r"^(?:技术栈|公司|岗位|职位|工作时间|任职时间|项目名称)[:：]",line.strip())):
            result.append({"id":f"item-{len(result)+1}","start_line":index,"text":line.strip()})
            active=True
        elif result and line.strip() and (active or not include_labels):
            result[-1]["text"]+="\n"+line.strip()
    return result

def rephrase_copy_feedback(source, candidate):
    """Narrow detection of unchanged or copy-and-append body; not a quality score."""
    def canonical(text):
        return re.sub(r"[^\w]", "", text).casefold()
    def body(text):
        text=MARKER.sub("",text)
        label=re.match(r"[^：:]{1,38}[：:]",text)
        return canonical(text[label.end():] if label else text)
    prior,next_units=units(source),units(candidate)
    if len(prior)!=len(next_units):
        return ["原有列表条目数量发生变化；换个说法应保留原有条目。"]
    failures=[]
    # Fixed company/role/date header lines are not prose. Check only substantial
    # introductory sentences before the first bullet, not short labels.
    old_intro=source.splitlines()[:prior[0]["start_line"]-1] if prior else source.splitlines()
    new_intro=candidate.splitlines()[:next_units[0]["start_line"]-1] if next_units else candidate.splitlines()
    intro=canonical("\n".join(new_intro))
    if any(len(canonical(line))>=24 and canonical(line) in intro for line in old_intro):
        failures.append("项目介绍：存在未重新组织的原文长句。")
    for old,new in zip(prior,next_units):
        left,right=body(old["text"]),body(new["text"])
        if left and (left==right or len(left)>=16 and left in right):
            failures.append(old["id"]+"：原正文没有重新组织，仅保留原句或附加文字。")
    return failures


def validate_review(source, candidate, tags, raw):
    expected=units(source,include_labels=set(tags)=={"concise"})
    if not expected or not tags:
        return [],[]
    rows=raw.get("unit_reviews",[])
    if not isinstance(rows,list):rows=[]
    by_id={r.get("id"):r for r in rows if isinstance(r,dict) and isinstance(r.get("id"),str)}
    reviews=[]; feedback=[]
    candidate_units=units(candidate,include_labels=set(tags)=={"concise"})
    aligned=len(candidate_units)==len(expected)
    for index,u in enumerate(expected):
        r=by_id.get(u["id"],{})
        status=r.get("status")
        why=r.get("reason")
        quote=r.get("candidate_quote")
        if status not in {"met","retain","revise"} or not isinstance(why,str) or not why.strip() or not isinstance(quote,str) or (status!="revise" and (not quote.strip() or quote not in candidate)):
            status,why,quote="revise","该条目的目标完成情况尚未得到可定位的评价",""
        # A cited quote must belong to the corresponding item, not merely any item.
        if status in {"met","retain"} and aligned:
            target=candidate_units[index]["text"]
            if quote not in target:
                status,why,quote="revise","候选引用不属于该条目",""
            elif status=="met" and any(t in tags for t in ("highlight_results","detailed","rephrase","emphasize_contribution","concise")) and re.sub(r"\s+","",u["text"])==re.sub(r"\s+","",target):
                status,why="revise","正文未改变；如原文已经满足目标须明确评价为 retain 并说明理由"
        # A rephrase request cannot justify retaining editable list text unchanged.
        if "rephrase" in tags and status=="retain":
            status,why="revise","换个说法要求重构可编辑正文"
        reviews.append({"id":u["id"],"status":status,"reason":why[:300],"candidate_quote":quote[:500] if isinstance(quote,str) else ""})
        if status=="revise":
            feedback.append(u["id"]+"："+why[:300])
    return reviews,feedback

def merge_approved(old, new, reviews):
    """Preserve approved list units only when unique labeled anchors align."""
    old_lines,new_lines=old.splitlines(),new.splitlines()
    if len(old_lines)!=len(new_lines):
        return new
    def label(line):
        line=MARKER.sub("",line)
        m=re.match(r"([^：:]{1,38})[：:]",line)
        return m[1].strip() if m else ""
    for r in reviews:
        if r.get("status") not in {"met","retain"}:continue
        quote=r.get("candidate_quote","")
        matches=[i for i,line in enumerate(old_lines) if quote and quote in line and MARKER.match(line)]
        if len(matches)!=1:continue
        i=matches[0]; key=label(old_lines[i])
        if key and key==label(new_lines[i]) and sum(label(l)==key for l in new_lines)==1:
            new_lines[i]=old_lines[i]
    return "\n".join(new_lines)
