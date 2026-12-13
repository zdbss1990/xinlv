"""Scoped, program-applied candidate patch; model never reprints other units."""
import re
from rewrite_goals import MARKER

def patch_targets(draft):
    lines=draft.splitlines(keepends=True)
    targets=[]
    for i,line in enumerate(lines):
        if MARKER.match(line):
            targets.append({"id":f"item-{len(targets)+1}","line":i,"text":line.rstrip("\r\n")})
    return targets

def named_targets(draft, instruction):
    matches=[]
    for unit in patch_targets(draft):
        heading=re.match(r"([^：:]{1,38})[：:]",MARKER.sub("",unit["text"]))
        if heading and re.split(r"[（(]",heading[1])[0].strip() in instruction:
            matches.append(unit)
    return matches

def apply_patch(draft, raw, fact):
    if not isinstance(raw,dict):
        raise ValueError("PATCH_SCHEMA")
    target=next((x for x in patch_targets(draft) if x["id"]==raw.get("unit_id")),None)
    text=raw.get("text")
    if not target or not isinstance(text,str) or not text.strip() or "\n" in text or "\r" in text or len(text)>4000:
        raise ValueError("PATCH_TARGET")
    # Preserve original list marker and named heading, even if the model changes one.
    marker=MARKER.match(target["text"])[0]
    old_body=MARKER.sub("",target["text"])
    heading=re.match(r"([^：:]{1,38}[：:])",old_body)
    body=MARKER.sub("",text.strip())
    if heading and not body.startswith(heading[0]):
        raise ValueError("PATCH_HEADING")
    number=lambda v:set(re.findall(r"\d+(?:\.\d+)?%?",re.sub(r"\s+%", "%", v.replace("％","%"))))
    answer=fact.rsplit("：",1)[-1]
    if not number(answer).issubset(number(body)):
        raise ValueError("PATCH_FACT_OMITTED")
    lines=draft.splitlines(keepends=True)
    old=lines[target["line"]]
    ending=old[len(old.rstrip("\r\n")):]
    lines[target["line"]]=marker+body+ending
    result="".join(lines)
    if result==draft:
        raise ValueError("PATCH_UNCHANGED")
    return result,target["id"]
