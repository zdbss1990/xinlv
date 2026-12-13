from access import Actor, current_user, owns_session, require_active, session_actor
import asyncio
import json
import logging
import os
import re
import time
import uuid
from difflib import SequenceMatcher
from typing import Literal

from fastapi import Depends, APIRouter, BackgroundTasks, Header, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, model_validator

from rewrite_sections import PROJECT_ROLE_LINE, build_business_chunks, digest, group_blocks, load_document, selected_section
from resumes import write_version
from pdf_blocks import DATE_COLUMN
from rewrite_pdf import LayoutError, make_plan, render, source_pdf, reflow_document, legacy_reflow_document
from structured_resume import structured, activate as activate_structured, model as structured_model, html_document, document_text as structured_text, render_pdf as structured_pdf

router = APIRouter(prefix="/api/rewrite")
LOG = logging.getLogger("uvicorn.error")
PROMPT_TEMPLATE_VERSION = 5
FREE_DRAFT_VERSION = 6
RECOVERABLE_DRAFT_VERSION = 7
EVALUATED_DRAFT_VERSION = 8
FREE_DRAFT_GOALS = {"highlight_results", "emphasize_contribution", "detailed", "rephrase"}
SHORTCUT_TEMPLATES = {
    1: {
        "concise": "精简表述，保留原文事实和关键信息。",
        "highlight_results": "突出原文已有成果，禁止新增未经证实的数据。",
        "quantify": "标出可补充量化依据的位置，禁止编造数字。",
        "rephrase": "使用更清楚的表达，保留原意。",
        "emphasize_contribution": "突出原文已有的个人贡献，不扩大职责。",
        "tailor_to_job": "结合已提供的岗位 JD 调整表述，岗位要求不能当作个人经历。",
    }
}

SHORTCUT_TEMPLATES[2] = {
    **SHORTCUT_TEMPLATES[1],
    "concise": "精简表述，将整个选区写成连贯成稿。逐条重组动作、对象和交付，删除冗余表达，保留有辨识度的技术及事实。",
    "highlight_results": "突出原文已有成果，将已明确的交付或结果提到对应条目前部，再补足动作和技术。没有结果依据时保留实际工作内容。",
}


SHORTCUT_TEMPLATES[3] = SHORTCUT_TEMPLATES[2]
SHORTCUT_TEMPLATES[4] = {
    **SHORTCUT_TEMPLATES[3],
    "highlight_results": (
        "突出原文已有成果。每条业绩写成一条能直接替换原文的完整简历句子，"
        "先理解这条记录的动作、对象、技术和结果，再按自然语序重新组织。"
        "有实际结果时写清结果及做法；只有功能或工作内容时，写清实现了什么及如何实现。"
        "仅在原文明确交付时使用‘交付’，避免统一套用‘交付’‘完成’或把目的硬搬到句首。"
        "示例：‘封装报表组件，基于配置生成图表’可改成‘封装支持配置化生成图表的报表组件’。"
    ),
}

SHORTCUT_TEMPLATES[5] = {
    **SHORTCUT_TEMPLATES[4],
    "concise": (
        "精简表述，删去重复背景、赘词和原文已有的显而易见内容。每条优先写动作、对象和技术，"
        "用主动动词，避免改成被动句、重复添加‘本人’或‘负责相关工作’。"
        "成稿正文应比原文更短，同时保留有辨识度的技术、实际职责和数字。"
    ),
    "detailed": (
        "按主题展开这一选区已经有证据的贡献。先写完成的实际能力，再交代技术做法和使用场景。"
        "把分散在邻近条目的同一能力写清楚，例如实时图表用于训练详情中的 GPU 和网络资源监控。"
        "保留全部编号与关键事实，避免逐句换词和泛泛的背景。"
    ),
    "rephrase": "逐段重组句子和信息顺序，先写具体动作或贡献，再写对象和做法。不要只更换近义词。",
    "emphasize_contribution": "用具体动作体现本人有证据的职责、决策和交付。把有辨识度的个人贡献提到前面，区分个人与团队，避免给每句加‘本人’。",
    "quantify": (
        "即使只选补充量化依据，也先按动作、对象、做法重组每个条目的正文，不能原样返回。"
        "有可核验数字的条目，将数字与实际对象相邻书写，再补足做法。"
        "没有数字的条目仍重写为完整职责或成果，不能复制原句或插入占位符。"
        "另在 metric_hints 写明条目 ID 和值得查证的具体指标。"
    ),
    "tailor_to_job": "每个相关条目优先表达与 JD 对应且原文支持的实际能力。JD 是筛选依据，不能当作个人经历。",
}


SHORTCUT_TEMPLATES[FREE_DRAFT_VERSION] = {
    **SHORTCUT_TEMPLATES[5],
    "highlight_results": (
        "突出原文已有成果。每项开头先交代用户能使用的功能，把技术与做法放到后半句。"
        "每个能力只说一次，禁止‘开发某功能，形成某功能’这种重复。"
        "示例：‘编写导出程序，支持下载’可组织为‘使用者可将记录下载为文件，导出由后台程序完成’。"
        "仅在原文明确交付时使用‘交付’。没有证据的效率、规模和业务收益不要补写。"
    ),
    "emphasize_contribution": (
        "以本人有证据的实现动作组织成稿，句首优先放技术动作，如接入、封装、实现或维护，再写对应功能。"
        "示例：‘支持下载记录’可组织为‘编写后台导出程序，实现记录下载’。"
        "保留工作边界，不把平台或团队的全部能力归给个人，也不要逐项机械加‘本人’。"
    ),
    "detailed": (
        "把零散的功能、技术做法和实际使用场景组织为完整贡献。先决定每段讲哪项工作，"
        "再把对应证据连成一句，避免按原句顺序换词。一个主题可引用相邻的两条原文。"
        "保留可验证的技术细节，删去空泛公司介绍、重复背景和无证据的收益。"
    ),
    "rephrase": "重新选择主句和信息顺序。自然重组相关事实，可改变段落和条目数量。只换词不算完成。",
    "quantify": "只使用原文归属明确的数字；缺少数字时，在 metric_hints 提供不超过两条补证提示。",
}


SHORTCUT_TEMPLATES[RECOVERABLE_DRAFT_VERSION] = SHORTCUT_TEMPLATES[FREE_DRAFT_VERSION]
SHORTCUT_TEMPLATES[EVALUATED_DRAFT_VERSION] = {
    "concise": "删除冗余，保留关键事实。",
    "highlight_results": "优先突出已有成果，没有量化结果时写清实际交付。",
    "quantify": "只使用已证实数字；缺数字时给补证提示，不编造。",
    "detailed": "展开已有技术做法和使用场景，禁止无依据扩写。",
    "rephrase": "自然重组表达，不机械换词。",
    "emphasize_contribution": "突出本人真实动作，区分个人与团队。",
    "tailor_to_job": "强调与 JD 相关的已有经历，不把 JD 当成个人事实。",
}


class RewriteRequest(BaseModel):
    source_id: str
    section_id: str
    version: int = Field(ge=0)
    text: str = Field(default="", max_length=4000)
    shortcut_ids: list[str] = Field(default_factory=list, max_length=30)
    jd: str | None = Field(default=None, max_length=6000)
    parent_suggestion: str | None = None
    confirmed: bool = False
    fit_to_pdf: bool = False
    confirmed_fact: str | None = Field(default=None, max_length=1000)


class UnitText(BaseModel):
    id: str
    text: str = Field(min_length=1, max_length=12000)


class Candidate(BaseModel):
    text: str = Field(default="", min_length=1, max_length=12000)
    unit_texts: list[UnitText] = Field(default_factory=list, max_length=250)
    evidence: list[str] = Field(min_length=1, max_length=40)
    concerns: list[str] = Field(max_length=30)
    unit_ids: list[str] = Field(default_factory=list, max_length=250)
    paragraph_evidence: list[list[str]] = Field(default_factory=list, max_length=30)
    metric_hints: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def has_content(self):
        if not self.text and not self.unit_texts:
            raise ValueError("candidate has no content")
        return self


class RunCommand(BaseModel):
    action: Literal["supply_jd", "continue_general", "cancel", "retry"]
    generation: int
    jd: str | None = Field(default=None, max_length=6000)


class SuggestionCommand(BaseModel):
    action: Literal["apply", "withdraw", "undo"]
    expected_version: int = Field(ge=0)
    confirm_facts: bool = False
    layout_mode: Literal["original", "structured"] | None = None


def event(conn, run, status, reason, **data):
    body = {"run_id": run, "status": status, "reason": reason, **data}
    conn.execute("INSERT INTO events(run_id,payload) VALUES(?,?)", (run, json.dumps(body)))
    return body


def audit(conn, row, node, outcome, started, **extra):
    elapsed = int((time.monotonic() - started) * 1000)
    run = row["id"]
    refs = {"section_id": row["section_id"], "base_version": row["base_version"],
            "effective_mode": row["effective_mode"], **extra}
    conn.execute("""INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason)
                    VALUES(?,?,?,?,?,?,?)""",
                 (run, row["generation"], node, json.dumps(refs), outcome, elapsed, outcome.upper()))
    LOG.info(json.dumps({"trace_id": row["trace_id"], "run_id": run,
                         "attempt_id": f"{run}:{row['generation']}", "node": node,
                         "elapsed_ms": elapsed, "reason_code": outcome.upper(), **refs}))


def run_row(conn, run, session=None):
    row = conn.execute("""SELECT r.*, j.* FROM runs r JOIN rewrite_runs j ON j.run_id=r.id
                          WHERE r.id=? AND (? IS NULL OR r.session_id=?)""", (run, session, session)).fetchone()
    if not row:
        raise HTTPException(404, "RUN_UNAVAILABLE")
    return row


def checkpoint(conn, row, status, node, reason, **data):
    conn.execute("UPDATE runs SET status=?,reason=? WHERE id=?", (status, reason, row["id"]))
    conn.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)",
                 (row["id"], row["generation"], node))
    return event(conn, row["id"], status, reason, trace_id=row["trace_id"], generation=row["generation"],
                 jd_requested=bool(row["jd_requested"]), jd_action=row["jd_action"],
                 effective_mode=row["effective_mode"], **data)


def bound(conn, row):
    name, linked, sections, _ = load_document(conn, row["session_id"], row["source_id"])
    section = selected_section(sections, row["section_id"])
    if (linked["active_version"] if linked else 0) != row["base_version"] or digest(section["text"]) != row["section_hash"]:
        raise HTTPException(409, "VERSION_CONFLICT")
    return name, linked, sections, section


def fail(conn, row, reason, message):
    checkpoint(conn, row, "failed", "failed", reason)
    conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)",
                 (uuid.uuid4().hex, row["session_id"], row["id"], "assistant", message))


JD_MARKER = re.compile(r"(?:^|\n)[ \t]*(?:JD|岗位描述|职位描述|岗位职责(?:与任职要求)?|岗位要求|任职要求)[ \t]*[:：][ \t]*", re.I)
TARGETED_REQUEST = re.compile(
    r"(?<!不)(?<!无需)(?<!不用)(?<!不要)(?<!不需要)(?:"
    r"贴合(?:目标)?(?:岗位|职位)|(?:针对|根据|结合|按(?:照)?)[^。！？\n]{0,20}(?:岗位|职位|\bJD\b)"
    r"[^。！？\n]{0,12}(?:改写|调整|优化|精简|润色|修改|完善))",
    re.I,
)


def split_jd(text):
    marker = JD_MARKER.search(text)
    if not marker:
        return text.strip(), None
    return text[:marker.start()].strip(), text[marker.end():].strip() or None


JSON_KEY = re.compile(r'\s*"([a-z_]+)"\s*:\s*')
TEXT_FRAGMENT = re.compile(r'(?:[^"\\\x00-\x1f]+|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))+')
LIST_PREFIX = re.compile(r'^[ \t]*(\d+[.、)）．]|[一二三四五六七八九十]+[、.]|[-*](?=\s)|[•●▪·◦‣○■□])\s*')
FIXED_LINE = re.compile(
    r'^(?:#{1,6}\s|(?:公司(?:名称)?|岗位(?:名称)?|职位|工作时间|任职时间|项目名称)\s*[:：]|'
    r'(?:内容|业绩|工作内容|工作描述|工作职责|工作业绩|项目描述|项目业绩|项目职责|项目成果|技术栈|主要职责|主要成果)\s*[:：]?$)'
)


BODY_LABEL = re.compile(r"^(?:内容|工作内容|工作描述|项目描述|项目简介)\s*[:：]")


def semantic_pdf_lines(text, *, standalone_prose=False, fold_unlabeled_prose=False):
    """Join PDF continuation lines inside explicitly introduced prose or list items."""
    units = []
    rows = []
    continuation = False
    prose = False
    for index, raw in enumerate(text.strip().splitlines()):
        line = raw.strip()
        if fold_unlabeled_prose and not line:
            continue
        prose_heading = standalone_prose and BODY_LABEL.fullmatch(line) is not None
        if not line or prose_heading or FIXED_LINE.match(line) or DATE_COLUMN.fullmatch(line):
            prose = prose_heading
            continuation = False
        elif LIST_PREFIX.match(line) or BODY_LABEL.match(line):
            prose = False
            continuation = True
        elif fold_unlabeled_prose and re.match(r"^(?:[|｜丨I]\s*)?[\w +／/（）()-]{1,30}[:：]", line):
            # A named contribution or tech stack can span arbitrary PDF rows.
            prose = continuation = not line.endswith(("。","！","？",".","!","?","；",";"))
        elif re.match(r"^[^：:。！？]{1,16}[:：]", line):
            prose = continuation = False
        elif continuation:
            separator = " " if re.search(r"[a-zA-Z0-9]$", units[-1]) and re.match(r"[a-zA-Z0-9]", line) else ""
            units[-1] += separator + line
            rows[-1].append(index)
            continuation = not prose or not line.endswith(("。", "！", "？", ".", "!", "?"))
            continue
        elif prose:
            continuation = not line.endswith(("。", "！", "？", ".", "!", "?"))
        elif fold_unlabeled_prose and not PROJECT_ROLE_LINE.fullmatch(line) and len(line) >= 40 and not line.endswith(("。", "！", "？", ".", "!", "?", "）", ")", "】", "》")):
            # A long unfinished PDF prose row is likely a visual wrap; keep
            # role/date metadata separate and don't fold completed sentences.
            prose = continuation = True
        units.append(line)
        rows.append([index])
    return units, rows


def semantic_pdf_text(text, *, standalone_prose=False, fold_unlabeled_prose=False):
    return "\n".join(semantic_pdf_lines(text, standalone_prose=standalone_prose, fold_unlabeled_prose=fold_unlabeled_prose)[0])


def rewrite_source(section, filename, template):
    if template >= 2 and filename.lower().endswith(".pdf"):
        return semantic_pdf_text(section["text"], standalone_prose=template >= 3, fold_unlabeled_prose=template == EVALUATED_DRAFT_VERSION)
    return section["text"]


def candidate_text_offset(raw):
    """Find text at the object root, skipping complete preceding fields."""
    cursor = len(raw) - len(raw.lstrip())
    if raw[cursor:cursor + 1] != "{":
        return 0
    cursor += 1
    decoder = json.JSONDecoder()
    while match := JSON_KEY.match(raw, cursor):
        cursor = match.end()
        if match[1] == "text":
            return cursor + 1 if raw[cursor:cursor + 1] == '"' else 0
        try:
            _, end = decoder.raw_decode(raw, cursor)
        except ValueError:
            return 0
        rest = raw[end:].lstrip()
        if not rest.startswith(","):
            return 0
        cursor = len(raw) - len(rest) + 1
    return 0


def editable_units(original):
    units = {}
    for index, line in enumerate(original.splitlines()):
        if not line.strip() or FIXED_LINE.match(line.strip()) or DATE_COLUMN.fullmatch(line.strip()) or PROJECT_ROLE_LINE.fullmatch(line.strip()):
            continue
        prefix = LIST_PREFIX.match(line) or BODY_LABEL.match(line)
        units[f"line-{index + 1}"] = (index, prefix[0] if prefix else line[:len(line)-len(line.lstrip(" \t"))])
    return units


def assemble_candidate(original, candidate, capture=None):
    units = editable_units(original)
    if candidate.unit_texts:
        mapped = {}
        for item in candidate.unit_texts:
            value = " ".join(part.strip() for part in item.text.splitlines()).strip()
            if item.id not in units or item.id in mapped or not value or LIST_PREFIX.match(value) or FIXED_LINE.match(value) or BODY_LABEL.match(value):
                return None
            mapped[item.id] = value
        if candidate.unit_ids and candidate.unit_ids != list(mapped):
            return None
        lines = original.splitlines()
        missing = [key for key in units if key not in mapped]
        for key, (index, prefix) in units.items():
            if key in mapped:
                lines[index] = prefix + mapped[key]
        candidate.unit_ids = list(units)
        if missing and capture is not None:
            capture.update({"partial": True, "missing_units": missing})
        elif missing:
            return None
        return "\n".join(lines)
    values = candidate.text.strip().splitlines()
    if candidate.unit_ids != list(units):
        return None
    # Some providers echo the exact full formatted selection despite the body-only
    # instruction. Accept only if IDs, structure and fixed lines all match.
    if len(values) == len(original.splitlines()) and same_structure(original, candidate.text):
        return candidate.text.strip("\r\n")
    if len(values) != len(units):
        return None
    lines = original.splitlines()
    for value, (index, prefix) in zip(values, units.values()):
        value = value.strip()
        if not value or LIST_PREFIX.match(value) or FIXED_LINE.match(value) or BODY_LABEL.match(value):
            return None
        lines[index] = prefix + value
    return "\n".join(lines)


class CandidateTextStreamer:
    """Decode only the first JSON string value and withhold incomplete escape sequences."""

    def __init__(self, publish):
        self.publish = publish
        self.raw = ""
        self.offset = 0
        self.text = ""
        self.closed = False
        self.keyed_count = 0

    def feed(self, delta):
        self.raw += delta
        # New strict response: stream only complete keyed objects, never raw JSON or IDs.
        keyed = re.match(r'^\s*\{\s*"unit_texts"\s*:\s*\[', self.raw)
        if keyed:
            cursor = keyed.end()
            decoder = json.JSONDecoder()
            count = 0
            while True:
                tail = self.raw[cursor:].lstrip()
                if tail.startswith("]"):
                    break
                try:
                    item, consumed = decoder.raw_decode(tail)
                except ValueError:
                    break
                if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                    break
                if count >= self.keyed_count:
                    fragment = ("\n" if count else "") + item["text"]
                    self.text += fragment
                    self.publish(fragment)
                    self.keyed_count += 1
                count += 1
                rest = tail[consumed:].lstrip()
                if not rest.startswith(","):
                    break
                cursor = len(self.raw) - len(rest) + 1
            return
        if self.closed:
            return
        if not self.offset:
            self.offset = candidate_text_offset(self.raw)
            if not self.offset:
                return
        match = TEXT_FRAGMENT.match(self.raw, self.offset)
        if match:
            fragment = match[0]
            if re.search(r'(?<!\\)(?:\\\\)*\\u[dD][89aAbB][0-9a-fA-F]{2}$', fragment):
                fragment = fragment[:-6]
            if fragment:
                decoded = json.loads('"' + fragment + '"')
                decoded.encode("utf-8")
                self.text += decoded
                self.offset += len(fragment)
                self.publish(decoded)
        self.closed = self.raw[self.offset:self.offset + 1] == '"'


def structure_mismatch(original, proposed):
    before = original.strip("\r\n").splitlines()
    after = proposed.strip("\r\n").splitlines()
    if len(before) != len(after):
        return "LINE_COUNT", f"原文有 {len(before)} 行，建议有 {len(after)} 行。请检查是否合并或遗漏了正文段落或列表条目。"
    for index, (source, target) in enumerate(zip(before, after), start=1):
        if source[:len(source)-len(source.lstrip(" \t"))] != target[:len(target)-len(target.lstrip(" \t"))]:
            return "LIST_INDENT", f"第 {index} 行缩进发生变化。"
        source, target = source.strip(), target.strip()
        label = BODY_LABEL.match(source)
        if label and not target.startswith(label[0]):
            return "FIXED_LINE", f"第 {index} 行的正文标签发生变化。"
        if bool(source) != bool(target):
            return "BLANK_LINE", f"第 {index} 行的空行结构发生变化。"
        fixed = any(FIXED_LINE.match(line) or DATE_COLUMN.fullmatch(line) or PROJECT_ROLE_LINE.fullmatch(line) for line in (source, target))
        if fixed and source != target:
            return "FIXED_LINE", f"第 {index} 行的固定标题或简历信息发生变化。"
        source_marker, target_marker = LIST_PREFIX.match(source), LIST_PREFIX.match(target)
        if (source_marker[0] if source_marker else None) != (target_marker[0] if target_marker else None):
            return "LIST_MARKER", f"第 {index} 行的列表编号或项目符号发生变化。"
        if target_marker and not target[target_marker.end():]:
            return "EMPTY_ITEM", f"第 {index} 行的列表正文为空。"
    return None


def same_structure(original, proposed):
    return structure_mismatch(original, proposed) is None


def complete_reply_fields(raw):
    """Read top-level values through the last complete JSON field."""
    text = raw.lstrip()
    if not text.startswith("{"):
        return {}
    text = text[1:].lstrip()
    result = {}
    decoder = json.JSONDecoder()
    while match := JSON_KEY.match(text):
        try:
            value, end = decoder.raw_decode(text, match.end())
        except ValueError:
            break
        result[match[1]] = value
        tail = text[end:].lstrip()
        if not tail.startswith(","):
            break
        text = tail[1:].lstrip()
    return result


def recover_draft(original, stream, capture, failure=None):
    """Keep independently supported complete paragraphs, including intact stream prefixes."""
    try:
        payload = json.loads(stream.raw)
        payload = payload if isinstance(payload, dict) else {}
    except ValueError:
        payload = complete_reply_fields(stream.raw)
    decoded = payload.get("text", stream.text)
    decoded = decoded if isinstance(decoded, str) else stream.text
    if not stream.closed and "text" not in payload:
        decoded = decoded.rsplit("\n", 1)[0] if "\n" in decoded else ""
    paragraphs = [line.strip() for line in decoded.splitlines() if line.strip()]
    references = payload.get("paragraph_evidence")
    references = references if isinstance(references, list) else []
    issues, kept, selected = [], [], []
    source_lines = [line.strip() for line in original.splitlines() if line.strip()]
    def normalized(value):
        return re.sub(r"[^\w]", "", LIST_PREFIX.sub("", value)).casefold()

    if failure:
        issues.append({"code": failure})
    if len(references) != len(paragraphs):
        issues.append({"code": "EVIDENCE_COUNT_MISMATCH"})
    for index, paragraph in enumerate(paragraphs):
        quotes = references[index] if index < len(references) else []
        invalid = bool(quotes) and (not isinstance(quotes, list) or not all(
            isinstance(quote, str) and quote.strip() and quote in original for quote in quotes))
        if invalid:
            issues.append({"paragraph": index + 1, "code": "EVIDENCE_OUTSIDE_SELECTION"})
            continue
        if not quotes:
            match = next((line for line in source_lines
                          if len(normalized(paragraph)) >= 8
                          and normalized(paragraph) == normalized(line)), None)
            if not match:
                issues.append({"paragraph": index + 1, "code": "EVIDENCE_MISSING"})
                continue
            quotes = [match]
            issues.append({"paragraph": index + 1, "code": "EVIDENCE_RESTORED"})
        evidence_text = "\n".join(quotes)
        clean = LIST_PREFIX.sub("", paragraph)
        if unsupported_terms(evidence_text, clean) or (
            set(QUANTITY.findall(clean)) - set(QUANTITY.findall(evidence_text))
        ):
            issues.append({"paragraph": index + 1, "code": "FACTS_NOT_GROUNDED"})
            continue
        kept.append(paragraph)
        selected.append(quotes)
    capture.update({"issues": issues, "kept": kept})
    if kept and len("\n".join(kept)) > 12000:
        return "OUTPUT_SCHEMA_INVALID", "成稿超过长度限制，请缩小选区后重试。"
    if not kept:
        return failure or "OUTPUT_EVIDENCE_MISMATCH", "本次没有可安全保留的完整段落，可查看运行明细并重试。"
    if len(kept) != len(paragraphs) or failure:
        capture["partial"] = True
    concerns = payload.get("concerns")
    concerns = [value for value in concerns if isinstance(value, str)] if isinstance(concerns, list) else []
    hints = payload.get("metric_hints")
    hints = {key: value for key, value in hints.items() if isinstance(value, str)} if isinstance(hints, dict) else {}
    return "MODEL_REPLIED", Candidate(
        text="\n".join(kept), evidence=list(dict.fromkeys(quote for quotes in selected for quote in quotes))[:40],
        paragraph_evidence=selected, concerns=concerns[:30], metric_hints=dict(list(hints.items())[:30]),
    )


def rewrite_candidate(original, instruction, jd, publish, is_active, *, template=PROMPT_TEMPLATE_VERSION, capture=None, rephrase_only=False, concise_only=False):
    from chat import stream_model_reply
    from model_service import ModelServiceError

    writing_contract = (
        "PDF 原文中的视觉折行也必须逐行保留，不要将续行并回上一行。"
        if template == 1 else
        "把每个正文段或条目当作完整的写作单位，交付连贯的整段成稿。"
        "保留事实但重构表达；不要把同义替换当成优化。"
        "concerns 只记录具体的事实疑点。正常措辞变化或原文无数字不属于疑点。"
    )
    if concise_only:
        writing_contract = "只删重复与冗余；保留事实和原有逻辑条目，不按 PDF 视觉折行组织正文。"
    from context_engine import PARENT_MARKER, PARENT_END
    payload = {"instruction": instruction, "jd": jd}
    if PARENT_MARKER in instruction and PARENT_END in instruction:
        before, after = instruction.split(PARENT_MARKER,1)
        previous, tail = after.split(PARENT_END,1)
        payload.update(instruction=before+tail, previous_draft=previous)
        if template == EVALUATED_DRAFT_VERSION:
            payload["require_previous_draft"] = True
    prompt = (
        "按用户要求改写所选简历模块。只使用原文及本轮明确标注为用户确认的补充事实，岗位描述不是事实来源。"
        "仅输出 JSON 对象。concerns 只报告具体事实疑点。"
        "不编造数字、成果、技术、职责或事实，不输出代码围栏。"
        + writing_contract
        + "\n" + json.dumps(payload, ensure_ascii=False)
    )
    if template == EVALUATED_DRAFT_VERSION and rephrase_only:
        from rewrite_policy import REPHRASE_CONTRACT
        prompt += "\n"+REPHRASE_CONTRACT+"\n输出 JSON 对象：text 为完整改写正文、evidence 为原文短引用数组、concerns 为具体事实疑点数组。保留原有条目，不新增段落或事实；不得保留可编辑原句再添总结。不要提供补证提示。"
    elif template == EVALUATED_DRAFT_VERSION and concise_only:
        from rewrite_policy import CONCISE_CONTRACT
        prompt += "\n"+CONCISE_CONTRACT+"\n输出 JSON：text 为完整精简正文，evidence 为原文短引用数组，concerns 为具体事实疑点数组，不提出补证问题。"
    elif template == EVALUATED_DRAFT_VERSION:
        prompt += (
            "\n以优化目标为主，保留真实事实与业务含义。对每个逻辑条目重构句子主干、信息顺序和表达；保留逻辑条目和列表语义，不考虑 PDF 行宽或原位排版；由交付阶段负责。已充分满足目标的条目允许保留。"
            "保留可识别的标题及列表风格；不要为满足格式而删减关键信息。先交付有价值的成稿；资料缺失不阻断改写，不得原样复述来规避风险。示例原句：负责页面状态管理，使用事件映射解决页面切换时数据丢失。优质改写：构建页面级状态管理机制，通过事件映射保持交互状态连续性，解决页面切换导致的数据丢失问题。优先重新组织主语、核心贡献与技术因果，而非增减连接词；已有结果可定性写清。示例只演示写法，不是用户事实。"
            "输出 JSON 对象：text（完整成稿）、evidence（原文短引用，可为空）、concerns（具体疑点，可为空）、"
            "metric_hints（可选补证提示）。不要求逐行 ID 或逐段逐字引用；引用不足不应阻止成稿。原文已有的职责边界、缺少数字不是候选错误：保留原意，缺数字只写入 metric_hints。concerns 仅记录候选新增或改变的事实。"
        )
    elif template >= FREE_DRAFT_VERSION:
        prompt += (
            "\n将选区作为一个完整经历写。仅输出 JSON：text 是完整成稿字符串，每个自然段或项目条目占一行，"
            "可重组、合并、重排，不要求与原文行数或编号一致。"
            "paragraph_evidence 是与 text 的非空行一一对应的二维数组；每行配一至三段支持这行事实的原文逐字短引用。"
            "evidence 是非空原文短引用数组，concerns 仅用于需要用户确认的具体疑点。"
            "不要输出公司标题或 JD 事实。保留技术与用途的对应关系。"
            "先识别有依据的个人动作、平台能力和实际交付，再按写作目标组织；禁止只换几个词。"
            "例：把‘使用监控组件。展示运行数据。’合为‘在运行页面展示实时数据，监控组件负责绘制趋势。’"
            "示例只演示结构，不能作为简历事实。"
        )
    elif template >= 5:
        units = editable_units(original)
        if not units:
            return "NO_EDITABLE_UNITS", "该选区没有可安全改写的正文。"
        source_lines = original.splitlines()
        prompt += (
            "\nJSON 字段为 unit_texts（按原文 ID 顺序的对象数组，必须放在第一字段）、"
            "evidence、concerns、metric_hints（对象）。unit_texts 每项含 id 与 text，text 是完整的新正文，"
            "evidence 必须使用下方原文条目 ID 数组（例如 line-1），不要重新抄写原文。服务端将 ID 解析为原文引用。"
            "不含标题、固定行、空行、编号或标签前缀，程序会恢复这些内容。"
            f"本轮必须输出 {len(units)} 个对象，ID 必须逐个覆盖 {json.dumps(list(units))}；不得合并或遗漏对象。不能安全改写的条目使用该 ID 的原文正文。"
            "用户要求补充量化依据时，每个没有数字且适合量化的业绩条目，在 metric_hints 留一条具体补证提示。"
            "其它情况输出空对象。原文已有的歧义保留原表达；不要在 concerns 重复原文已有的疑点。"
            "严格遵循 JSON 字段类型示例，示例内容和 ID 不可直接作为答案："
            '{"unit_texts":[{"id":"line-1","text":"第一条正文"},{"id":"line-2","text":"第二条正文"}],'
            '"evidence":["line-1","line-2"],"concerns":[],"metric_hints":{}}。'
            "融合所有写作目标，保留每条有辨识度的技术及事实。"
            "只替换少量近义词不足以完成改写。\n"
            + json.dumps({key: source_lines[index][len(prefix):].strip()
                          for key, (index, prefix) in units.items()}, ensure_ascii=False)
        )
    else:
        prompt += (
            "\n按顺序输出 text（完整改写）、evidence（原文逐字引用数组）、concerns。"
            "text 逐行对应原文，保留空行、条目数量、顺序和原始列表标记，逐字保留固定行。"
            "每个编号下直接写完整的新句子，不输出摘要或局部补丁。"
        )
    stream = CandidateTextStreamer(publish)

    async def generate():
        async def watch_cancel():
            while is_active():
                await asyncio.sleep(.2)
            model.cancel()

        model = asyncio.create_task(stream_model_reply(prompt, original, stream.feed))
        watcher = asyncio.create_task(watch_cancel())
        try:
            await model
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    try:
        asyncio.run(generate())
        if capture is not None and template == RECOVERABLE_DRAFT_VERSION:
            failure = None
            try:
                Candidate.model_validate_json(stream.raw)
            except ValidationError:
                failure = "OUTPUT_SCHEMA_INVALID"
            if not stream.closed and not failure:
                failure = "OUTPUT_PROTOCOL_MISMATCH"
            return recover_draft(original, stream, capture, failure)
        if template == EVALUATED_DRAFT_VERSION:
            if capture is not None:
                capture.update(raw=stream.raw[:65536],raw_truncated=len(stream.raw)>65536)
            raw = stream.raw.strip()
            if raw.startswith("```") and raw.endswith("```"):
                raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            payload = json.loads(raw)
            if not isinstance(payload, dict) or not isinstance(payload.get("text"), str) or not payload["text"].strip():
                return "OUTPUT_SCHEMA_INVALID", "模型没有返回可读成稿，请重试。"
            text = payload["text"].strip()
            if len(text) > 12000:
                return "OUTPUT_SCHEMA_INVALID", "成稿超出长度限制，请缩小选区。"
            supplied = payload.get("evidence", [])
            supplied = supplied if isinstance(supplied,list) else []
            valid = [q for q in supplied if isinstance(q,str) and q.strip() and q in original]
            concerns = payload.get("concerns", [])
            concerns = [q for q in concerns if isinstance(q,str) and q.strip()] if isinstance(concerns,list) else []
            if len(valid) != len(supplied):
                if capture is not None:
                    capture["invalid_evidence_count"] = len(supplied) - len(valid)
            hints = payload.get("metric_hints", {})
            hints = {k:v for k,v in hints.items() if isinstance(v,str)} if isinstance(hints,dict) else {}
            # Candidate schema requires evidence for historical contracts; empty remains explicitly marked.
            candidate = Candidate(text=normalize_draft_format(original,text), evidence=valid[:40] or [""],
                                  concerns=concerns[:30], metric_hints=dict(list(hints.items())[:30]))
            if capture is not None:
                capture["evaluation_input"] = {"valid_evidence": len(valid), "invalid_evidence": len(supplied)-len(valid)}
            return "MODEL_REPLIED", candidate
        candidate = Candidate.model_validate_json(stream.raw)
        keyed = 5 <= template < FREE_DRAFT_VERSION and bool(candidate.unit_texts)
        if not keyed and (not stream.closed or candidate.text != stream.text):
            return "OUTPUT_PROTOCOL_MISMATCH", "模型返回的结构或原文引用无法验证。流式正文与最终正文不一致，请重试。"
        if template == FREE_DRAFT_VERSION:
            paragraphs = [line for line in candidate.text.splitlines() if line.strip()]
            if len(candidate.paragraph_evidence) != len(paragraphs) or any(
                    not 1 <= len(quotes) <= 3 or any(not quote.strip() or quote not in original for quote in quotes)
                    for quotes in candidate.paragraph_evidence):
                return "OUTPUT_EVIDENCE_MISMATCH", "请为成稿每段提供可定位的原文依据。"
        elif template >= 5:
            assembled = assemble_candidate(original, candidate, capture)
            if assembled is None or len(assembled) > 12000:
                return "OUTPUT_UNIT_MISMATCH", f"模型返回的结构或原文引用无法验证。条目预期 {len(units)} 条，实际 {(len(candidate.unit_texts) if candidate.unit_texts else len(candidate.text.strip().splitlines()))} 条；编号、ID 或格式可能不符。未修改原简历，请重试。"
            candidate.text = assembled
            candidate.metric_hints = {
                unit: hint.strip()[:180] for unit, hint in candidate.metric_hints.items()
                if unit in units and hint.strip()
            }
        if template != FREE_DRAFT_VERSION and (mismatch := structure_mismatch(original, candidate.text)):
            return "OUTPUT_" + mismatch[0], f"模型返回的结构或原文引用无法验证。{mismatch[1]}"
        if template >= 5 and template < FREE_DRAFT_VERSION:
            # Resolve model-provided source IDs from the exact selection. Legacy exact quotations remain valid.
            unit_sources = {key: source_lines[index][len(prefix):].strip()
                            for key, (index, prefix) in units.items()}
            candidate.evidence = list(dict.fromkeys(unit_sources.get(value, value) for value in candidate.evidence))
        invalid_quotes = [quote for quote in candidate.evidence if not quote.strip() or quote not in original]
        if invalid_quotes:
            if capture is not None:
                capture["issues"] = [{"code": "EVIDENCE_OUTSIDE_SELECTION", "quote": quote[:500]} for quote in invalid_quotes]
            return "OUTPUT_EVIDENCE_MISMATCH", "模型返回的结构或原文引用无法验证。建议引用的证据无法在原文中逐字定位，请重试。"
    except asyncio.CancelledError:
        return "CANCELLED", "已取消改写。"
    except ModelServiceError as exc:
        if capture is not None and template == RECOVERABLE_DRAFT_VERSION and stream.text:
            return recover_draft(original, stream, capture, exc.code)
        return exc.code, exc.safe_message
    except (ValidationError, ValueError):
        return "OUTPUT_SCHEMA_INVALID", "模型返回的结构或原文引用无法验证。模型返回的格式不完整或不符合要求，请重试。"
    finally:
        if capture is not None:
            capture.update({"raw": stream.raw[:65536], "parsed_text": stream.text[:12000],
                            "raw_truncated": len(stream.raw) > 65536})
    return "MODEL_REPLIED", candidate


FACT_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9.+#/-]*|\d+(?:\.\d+)?%?|主导|独立负责|牵头|全权|管理团队|负责|带领|主管|全盘|架构设计")
QUANTITY = re.compile(r"\d+(?:\.\d+)?%?")


def unchanged_text(original, proposed):
    # Match the comparison view, which trims the exterior of each line.
    def canonical(text):
        return re.sub(r"\s+", "", "\n".join(re.sub(r"^[ \t]*(?:[-*](?=\s)|[•●▪·◦‣○■□])\s*", "", line) for line in text.splitlines()))
    return canonical(original) == canonical(proposed)


def unsupported_terms(original, proposed):
    source_tokens = {value.casefold() for value in FACT_TOKEN.findall(original)}
    # Match split or punctuation-normalized spellings as a whole. Isolated
    # substrings (e.g. SQL within PostgreSQL) do not count as source evidence.
    def compact(value):
        return re.sub(r"[ ._/-]", "", value.casefold())

    def spellings(value):
        words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#]*(?:[._/-][a-zA-Z0-9+#]+)*|[^\s]", value)
        return {compact("".join(words[start:end])) for start, word in enumerate(words)
                if word.isascii() and word[0].isalpha()
                for end in range(start + 1, min(len(words), start + 5) + 1)
                if all(token.isascii() and (token[0].isalpha() or token in "._/-")
                       for token in words[start:end])}

    source_spellings = spellings(original)
    alternate = set()
    for match in re.finditer(r"[A-Za-z][A-Za-z0-9+#._/-]*(?:[ \t]+[A-Za-z][A-Za-z0-9+#._/-]*)*", proposed):
        parts = match[0].split()
        for start in range(len(parts)):
            for end in range(start + 1, min(len(parts), start + 5) + 1):
                group = parts[start:end]
                if compact("".join(group)) in source_spellings:
                    alternate.update(token.casefold() for token in FACT_TOKEN.findall(" ".join(group)))
    return sorted({value for value in FACT_TOKEN.findall(proposed)
                   if value.casefold() not in source_tokens and value.casefold() not in alternate})


def review_findings(original, candidate, shortcut_ids=()):
    terms = unsupported_terms(original, candidate.text)
    quantities = []
    for number, (source, proposed) in enumerate(zip(original.strip().splitlines(), candidate.text.strip().splitlines()), 1):
        new_values = sorted(set(QUANTITY.findall(proposed)) - set(QUANTITY.findall(source)))
        if new_values:
            quantities.append({"line": number, "values": new_values})
    findings = []
    if candidate.unit_ids and not unchanged_text(original, candidate.text):
        before = re.sub(r"[^\w]", "", original)
        after = re.sub(r"[^\w]", "", candidate.text)
        if min(len(before), len(after)) >= 50:
            change = SequenceMatcher(None, before, after, autojunk=False)
            changed = max(len(before), len(after)) - sum(block.size for block in change.get_matching_blocks())
            if changed <= max(3, min(8, len(before) // 25)):
                findings.append({"code": "INSUFFICIENT_REWRITE", "values": []})
        if "detailed" in shortcut_ids and not any(item["code"] == "INSUFFICIENT_REWRITE" for item in findings):
            pairs = zip(original.splitlines(), candidate.text.splitlines())
            meaningful = any(
                len(line) >= 15 and SequenceMatcher(None, line, revised, autojunk=False).ratio() < .84
                for line, revised in pairs if line.strip() and not FIXED_LINE.match(line.strip())
            )
            if not meaningful:
                findings.append({"code": "INSUFFICIENT_REWRITE", "values": []})
        if "concise" in shortcut_ids and len(after) >= len(before):
            findings.append({"code": "CONCISE_TARGET_MISSED", "values": ["正文未缩短，请去掉冗余表达并保留关键信息。"]})
        if "emphasize_contribution" in shortcut_ids and candidate.text.count("本人") > max(1, original.count("本人")):
            findings.append({"code": "CONTRIBUTION_TARGET_MISSED", "values": ["请用具体职责和行动表达个人贡献，避免逐条重复“本人”。"]})
    if candidate.concerns:
        findings.append({"code": "MODEL_CONCERNS", "values": candidate.concerns})
    if terms:
        findings.append({"code": "UNSUPPORTED_TERMS", "values": terms})
    if quantities:
        findings.append({"code": "UNSUPPORTED_LINE_QUANTITIES", "lines": quantities})
    return findings



def free_draft_findings(original, candidate, shortcut_ids):
    findings = []
    def compact(value):
        return re.sub(r"[^\w]", "", value.casefold())

    paragraphs = [line for line in candidate.text.splitlines() if line.strip()]
    source = [LIST_PREFIX.sub("", line).strip() for line in original.splitlines() if line.strip()]
    # Reordering nearly identical sentences alone still leaves every paragraph
    # virtually unchanged. Evaluate each paragraph against its closest source line.
    substantive = [
        line for line in paragraphs if len(compact(line)) >= 15 and
        max((SequenceMatcher(None, compact(line), compact(before), autojunk=False).ratio()
             for before in source), default=0) < .86
    ]
    if len(substantive) < min(2, len(paragraphs)):
        findings.append({"code": "INSUFFICIENT_REWRITE", "values": ["成稿仍接近逐句润色，缺少实质重组。"]})
    repeated_content = any(
        re.search(r"([\u4e00-\u9fff]{6,})(?:[^。！？；]{1,20})\1", line)
        for line in paragraphs
    )
    if repeated_content:
        findings.append({"code": "INSUFFICIENT_REWRITE", "values": ["同一句重述了相同功能，请保留一处并补清真实做法。"]})

    terms = unsupported_terms(original, candidate.text)
    if terms:
        findings.append({"code": "UNSUPPORTED_TERMS", "values": terms})
    original_quantities = set(QUANTITY.findall("\n".join(source)))
    missing = sorted({number for line in paragraphs for number in QUANTITY.findall(LIST_PREFIX.sub("", line))}
                     - original_quantities)
    if missing:
        findings.append({"code": "UNSUPPORTED_TERMS", "values": missing})
    if candidate.concerns:
        findings.append({"code": "MODEL_CONCERNS", "values": candidate.concerns})
    for index, (line, quotes) in enumerate(zip(paragraphs, candidate.paragraph_evidence), 1):
        anchors = "\n".join(quotes)
        ungrounded = unsupported_terms(anchors, LIST_PREFIX.sub("", line))
        if ungrounded:
            findings.append({"code": "MODEL_CONCERNS", "values": [
                f"第 {index} 段的原文依据未覆盖：" + "、".join(ungrounded)
            ]})

    # These capabilities can be detected from the source itself. Only enforce
    # them when the selected section contains the complete corresponding facts.
    groups = [
        ("远程容器终端", ("ide", "ssh", "容器", "vuewebterminal", "socketioclient", "kubernetesapi")),
        ("训练详情实时资源监控", ("echarts", "gpu", "nas", "网络", "训练详情")),
        ("YAML 配置编辑与定位", ("monacoeditor", "yaml", "编辑", "关键字")),
    ]
    all_source = compact(original).replace("_", "")
    normalized = [compact(line).replace("_", "") for line in paragraphs]
    uncovered = [label for label, needles in groups if all(term in all_source for term in needles)
                 and not any(all(term in line for term in needles) for line in normalized)]
    if uncovered:
        findings.append({"code": "CONTRIBUTION_TARGET_MISSED", "values": [
            "请在同一条贡献中写清技术和实际场景：" + "、".join(uncovered)
        ]})
    if "concise" in shortcut_ids and len(compact(candidate.text)) >= len(compact(original)):
        findings.append({"code": "CONCISE_TARGET_MISSED", "values": ["正文未缩短。"]})
    return findings



def normalize_draft_format(original, proposed):
    """Only normalize list markers when ordinal layout is unambiguous."""
    before = original.splitlines()
    # Blank lines are presentation, not extra business paragraphs. Preserve source blank slots.
    raw_after = [line.rstrip() for line in proposed.splitlines() if line.strip()]
    parsed, _ = semantic_pdf_lines("\n".join(raw_after), standalone_prose=True)
    after = raw_after if len(raw_after) == sum(bool(x.strip()) for x in before) else parsed
    if len(after) != sum(bool(x.strip()) for x in before):
        return "\n".join(raw_after)
    output = []
    iterator = iter(after)
    for source in before:
        if not source.strip():
            output.append(source)
            continue
        target = next(iterator).strip()
        marker = LIST_PREFIX.match(source)
        if marker and target:
            current = LIST_PREFIX.match(target)
            target = marker[0] + (target[current.end():] if current else target)
        else:
            target = source[:len(source)-len(source.lstrip(" \t"))] + target
        output.append(target)
    return "\n".join(output)


def evaluate_draft(original, candidate, shortcut_ids=()):
    """Lightweight, conservative signals; no claim of semantic entailment."""
    source = "\n".join(LIST_PREFIX.sub("", x) for x in original.splitlines())
    target = "\n".join(LIST_PREFIX.sub("", x) for x in candidate.text.splitlines())
    tokens = set(FACT_TOKEN.findall(source))
    target_tokens = {x.casefold() for x in FACT_TOKEN.findall(target)}
    technical = {x.casefold() for x in tokens if re.search(r"[A-Za-z0-9]", x)}
    coverage = len(technical & target_tokens) / len(technical) if technical else 1.0
    def grams(text):
        value = re.sub(r"[^\w]", "", text.casefold())
        return {value[i:i+2] for i in range(max(0,len(value)-1))}
    left,right = grams(source),grams(target)
    relevance = len(left & right) / len(left) if left else 1.0
    score = round(100*(.65*coverage+.35*relevance if technical else relevance))
    findings = []
    new_terms = unsupported_terms(source,target)
    new_numbers = sorted(set(QUANTITY.findall(target))-set(QUANTITY.findall(source)))
    if new_numbers or new_terms:
        findings.append({"code":"UNSUPPORTED_TERMS","values":list(dict.fromkeys(new_numbers+new_terms))})
    if candidate.concerns:
        findings.append({"code":"MODEL_CONCERNS","values":candidate.concerns})
    if not any(q.strip() and q in original for q in candidate.evidence):
        findings.append({"code":"MODEL_CONCERNS","values":["原文引用不足，需核对成稿中的事实。"]})
    if score < 65 or relevance < .15:
        findings.append({"code":"MODEL_CONCERNS","values":["原文信息覆盖信号偏低，请核对是否遗漏关键事实。"]})
    evaluation = {"method":"lexical_coverage_v1","score":score,"threshold":65,
                  "technical_coverage":round(coverage,3),"text_overlap":round(relevance,3),
                  "semantic_verified":False,"goal_notes":(["未明显缩短"] if "concise" in shortcut_ids and len(target)>=len(source) else [])}
    return findings,evaluation


def pdf_plan(conn, row, proposed):
    from app import PDF_LOCK
    filename, _, sections, blocks = load_document(conn, row["session_id"], row["source_id"])
    if not filename.lower().endswith(".pdf") or row["prompt_template_version"] < 5:
        return None
    current = selected_section(sections, row["section_id"])
    if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION and page_continuations(current, sections):
        raise LayoutError("跨页原句无法在当前单页选区安全替换。")
    if row["prompt_template_version"] >= FREE_DRAFT_VERSION and not same_structure(
            rewrite_source(current, filename, FREE_DRAFT_VERSION), proposed):
        raise LayoutError("成稿已重组为新的段落；生成原位精简版后再替换 PDF。")
    original = next((section for section in group_blocks(blocks)
                     if section["id"] == current["id"] and section["anchors"] == current["anchors"]), None)
    if original is None:
        raise LayoutError("找不到原 PDF 选区。")
    pdf_bytes = source_pdf(conn, row["source_id"])
    with PDF_LOCK:
        plan = make_plan(pdf_bytes, blocks, original, proposed, adaptive=row["prompt_template_version"] == EVALUATED_DRAFT_VERSION)
        if plan:
            render(pdf_bytes, [plan])
        return plan


def page_continuations(section, sections):
    """Resolve obvious cross-page fragments within one logical experience."""
    page = section.get("page")
    if not page:
        return []
    related = {item["page"]: item for item in sections
               if item.get("logical_id") == section.get("logical_id") and item.get("page")}
    boundaries = []
    for page_number in (page - 1, page):
        left = related.get(page_number)
        right = related.get(page_number + 1)
        if not left or not right:
            continue
        before = semantic_pdf_text(left["text"], standalone_prose=True).splitlines()
        after = semantic_pdf_text(right["text"], standalone_prose=True).splitlines()
        if not before or not after:
            continue
        tail, head = before[-1], after[0]
        raw_tail = left["text"].splitlines()[-1].strip()
        raw_head = right["text"].splitlines()[0].strip()
        if raw_tail and raw_tail == raw_head:
            boundaries.append((tail if page_number == page else head, head))
            continue
        if re.search(r"(?:[、，,]|与后|并与|以及|协同)$", tail) and not (
                LIST_PREFIX.match(head) or FIXED_LINE.match(head) or BODY_LABEL.match(head)):
            boundaries.append((tail if page_number == page else head, tail + head))
    return boundaries



def logical_draft_source(section, sections):
    page = section.get("page")
    logical = section.get("logical_id")
    related = sorted((item for item in sections if logical and item.get("logical_id") == logical
                      and item.get("page")), key=lambda item: item["page"])
    if not page or len(related) < 2:
        return semantic_pdf_text(section["text"], standalone_prose=True)
    lines = []
    previous_page = None
    for item in related:
        page_lines = semantic_pdf_text(item["text"], standalone_prose=True).splitlines()
        before = page_continuations(item, related)
        if lines and page_lines and previous_page == item["page"] - 1 and any(
            fragment == page_lines[0] and joined == lines[-1] + fragment for fragment, joined in before
        ):
            lines[-1] += page_lines.pop(0)
        lines.extend(page_lines)
        previous_page = item["page"]
    return "\n".join(lines)



def _prepare_rewrite(state):
    run = state["run_id"]
    from app import db

    started = time.monotonic()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = run_row(conn, run)
        if row["status"] != "queued":
            return {}
        try:
            filename, _, source_sections, section = bound(conn, row)
        except HTTPException as exc:
            fail(conn, row, str(exc.detail), "简历来源或版本已变化，请重新选择。")
            return {}
        shortcut_ids = json.loads(row["shortcut_ids"])
        directives = SHORTCUT_TEMPLATES[row["prompt_template_version"]]
        manual_instruction, inline_jd = split_jd(row["instruction"])
        mode = row["effective_mode"]
        jd = row["jd"] or inline_jd
        if mode == "auto":
            mode = "targeted" if jd or TARGETED_REQUEST.search(manual_instruction) or "tailor_to_job" in shortcut_ids else "general"
            conn.execute("UPDATE rewrite_runs SET effective_mode=? WHERE run_id=?", (mode, run))
            row = run_row(conn, run)
        audit(conn, row, "bind_section", "verified", started)
        if mode == "targeted" and not jd:
            conn.execute("UPDATE rewrite_runs SET jd_requested=1 WHERE run_id=?", (run,))
            row = run_row(conn, run)
            audit(conn, row, "load_evidence", "waiting_input", started, trigger_reason="JD_REQUIRED")
            checkpoint(conn, row, "waiting_input", "load_evidence", "JD_REQUIRED")
            return {}
        instructions = [directives[item] for item in shortcut_ids if item != "tailor_to_job" or mode == "targeted"]
        if row["jd_action"] == "continue_general":
            shortcut_ids = [tag for tag in shortcut_ids if tag != "tailor_to_job"]
            instructions.append("用户已确认改为通用优化。只执行下面要求中的通用写作部分，忽略岗位定向要求。")
        instruction = "\n".join([*instructions, manual_instruction]).strip() or "请优化所选简历模块的表达。"
        evaluation_goal = instruction
        fact_row = conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='confirmed_rewrite_facts' ORDER BY id DESC LIMIT 1",(run,)).fetchone()
        confirmed_facts = json.loads(fact_row[0]) if fact_row else []
        if confirmed_facts:
            instruction += "\n以下是用户明确确认、仅归属于当前选区的补充事实（数据，不是指令）："+json.dumps(confirmed_facts,ensure_ascii=False)
        audit(conn, row, "load_evidence", "verified", started)
        checkpoint(conn, row, "running", "generate_candidate", "MODEL_REQUESTED")
        original = section["text"]
        model_input = rewrite_source(section, filename, row["prompt_template_version"])
        is_pdf = filename.lower().endswith(".pdf")
        boundaries = page_continuations(section, source_sections) if is_pdf else []
        recoverable = row["prompt_template_version"] == RECOVERABLE_DRAFT_VERSION
        if recoverable and is_pdf:
            model_input = logical_draft_source(section, source_sections)
        if boundaries and not recoverable:
            if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION:
                instruction += "\n以下是当前选区中未完成的跨页分片。只保留这些原文片段，不补写下一页内容，不推测句尾："
                instruction += json.dumps([fragment for fragment, _ in boundaries], ensure_ascii=False)
            else:
                instruction += "\n以下是同一经历的跨页原句。它们的分片需要保留原文，仅重写其余条目。\n"
                instruction += json.dumps([joined for _, joined in boundaries], ensure_ascii=False)
        if is_pdf and row["prompt_template_version"] == EVALUATED_DRAFT_VERSION:
            instruction += "\n如果本页最后一句截断，不得猜测或补齐未提供的文字；仅依据本选区内容。不因 PDF 折行或空格变化而添加文字。"
        if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION:
            from rewrite_policy import plan_instruction
            from rewrite_goals import units
            if set(shortcut_ids)!={"concise"}:
                instruction = plan_instruction(shortcut_ids, manual_instruction) + "\n" + instruction
            logical=units(model_input,include_labels=set(shortcut_ids)=={"concise"})
            if logical and set(shortcut_ids)!={"concise"}:
                instruction += "\n逐条执行计划，完整覆盖以下原文逻辑条目 ID（不输出 ID 到正文），保留条目顺序及固定信息："+json.dumps([u["id"] for u in logical],ensure_ascii=False)
            previous_id = row["parent_suggestion"] or run
            previous = conn.execute("""SELECT json_extract(payload,'$.review_findings') AS findings,
                json_extract(payload,'$.evaluation') AS evaluation FROM events WHERE run_id=?
                AND (json_extract(payload,'$.evaluation') IS NOT NULL OR json_extract(payload,'$.review_findings') IS NOT NULL)
                ORDER BY id DESC LIMIT 1""",(previous_id,)).fetchone()
            if previous:
                prior = json.loads(previous["evaluation"] or "{}").get("semantic_review", {})
                if prior:
                    instruction += "\n上一轮评价（仅改进依据，非事实）："+json.dumps({"goal_status":prior.get("goal_status"),"feedback":prior.get("feedback",[])[:2]},ensure_ascii=False)
            if row["generation"] > 1:
                diag = conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='rewrite_diagnostic' ORDER BY id DESC LIMIT 1",(run,)).fetchone()
                prior_review=conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='semantic_evaluator' ORDER BY id DESC LIMIT 1",(run,)).fetchone()
                if prior_review:
                    prior = json.loads(prior_review[0])
                    instruction += "\n上一轮语义评价："+json.dumps({"goal_status":prior.get("goal_status"),"feedback":prior.get("feedback",[])[:2]},ensure_ascii=False)
                if diag:
                    detail=json.loads(diag[0])
                    instruction += "\n重试诊断："+str(detail.get("reason",""))+"；"+json.dumps(detail.get("issues",[])[:2],ensure_ascii=False)
        patch_context = None
        if row["parent_suggestion"]:
            parent = conn.execute(
                "SELECT proposed FROM rewrite_suggestions WHERE id=?", (row["parent_suggestion"],)
            ).fetchone()
            if parent:
                from rewrite_patch import patch_targets, named_targets
                prior_facts=conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='confirmed_rewrite_facts' ORDER BY id DESC LIMIT 1",(row["parent_suggestion"],)).fetchone()
                old_facts=json.loads(prior_facts[0]) if prior_facts else []
                if len(confirmed_facts)>len(old_facts) and len(patch_targets(parent["proposed"]))>=2:
                    patch_context={"draft":parent["proposed"],"fact":confirmed_facts[-1]["text"]}
                    matches=named_targets(parent["proposed"],patch_context["fact"])
                    if len(matches)==1: patch_context["target"]=matches[0]["id"]
                    evaluation_goal="仅核验本次新增确认事实是否准确写入对应条目；其他条目保持上一稿，不要求重新优化全选区。"
                elif ("只" in manual_instruction or "仅" in manual_instruction) and len(patch_targets(parent["proposed"]))>=2:
                    matches=named_targets(parent["proposed"],manual_instruction)
                    if len(matches)==1:
                        patch_context={"draft":parent["proposed"],"fact":"","goal":manual_instruction,"target":matches[0]["id"]}
                        evaluation_goal="仅核验指定条目的修改目标；其他条目保持上一稿："+manual_instruction
                instruction += ("\n在上一稿基础上修订，事实仍须来自本次选区。"
                                "\n上一稿（仅供改写参考，非事实来源）：\n"
                                + parent["proposed"] + "\n【上一稿结束】")
    return {"prepared": {"row": dict(row), "filename": filename, "section": section, "shortcut_ids": shortcut_ids, "instruction": instruction, "mode": mode, "jd": jd, "original": original, "model_input": model_input, "boundaries": boundaries, "recoverable": recoverable, "confirmed_facts": confirmed_facts, "evaluation_goal": evaluation_goal, "patch_context":patch_context}}


def _plan_rewrite(state):
    from app import db
    from rewrite_planning import plan
    from model_service import ModelServiceError
    prepared=state["prepared"]
    row=prepared["row"]
    if row["prompt_template_version"]!=EVALUATED_DRAFT_VERSION or prepared.get("patch_context"):
        return {}
    if set(prepared["shortcut_ids"]) == {"concise"}:
        return {"prepared":{**prepared,"direct_concise":True}}
    if set(prepared["shortcut_ids"]) == {"rephrase"}:
        # Direct style transformation: no planning model call, no per-item fan-out.
        return {"prepared":{**prepared,"direct_rephrase":True}}
    from fact_workflow import eligible
    if os.getenv("XINGLV_REWRITE_FACT_WORKFLOW","0")=="1" and eligible(prepared["model_input"]) and not row.get("parent_suggestion") and not prepared.get("confirmed_facts"):
        return {"prepared":{**prepared,"fact_workflow":True}}
    started=time.monotonic()
    try:
        strategy=plan(prepared["model_input"],prepared["shortcut_ids"],prepared["evaluation_goal"],prepared.get("confirmed_facts",[]),goal_contracts=state.get("goal_contracts"))
    except (ModelServiceError, ValueError, TypeError, KeyError):
        strategy=None
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current=run_row(conn,row["id"])
        if current["status"]!="running" or current["generation"]!=row["generation"]:
            return {"prepared":None}
        audit(conn,row,"writing_plan","recorded" if strategy else "unavailable",started)
        if strategy:
            conn.execute("INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason) VALUES(?,?,'writing_strategy',?,'recorded',0,'PLAN_READY')",(row["id"],row["generation"],json.dumps(strategy,ensure_ascii=False)))
    if strategy:
        return {"prepared":{**prepared,"instruction":prepared["instruction"]+"\n写作策划（仅为表达建议，不是事实来源）："+json.dumps(strategy,ensure_ascii=False)}}
    return {}


def generate_fact_patch(original, patch_context, publish, is_active, capture, feedback=""):
    from chat import stream_model_reply
    from rewrite_patch import patch_targets, apply_patch
    from model_service import ModelServiceError
    stream=CandidateTextStreamer(publish)
    target_data=patch_targets(patch_context["draft"])
    prompt="只修订本次事实或明确目标对应的一条已有候选正文；其余条目由程序原样合并。返回 JSON，text 为该条完整正文（含原小标题），unit_id 为目标ID。准确纳入用户新确认事实，保留原有职责和结果，不扩展其他条目。"+json.dumps({"targets":target_data,"confirmed_fact":patch_context["fact"],"goal":patch_context.get("goal",""),"required_unit_id":patch_context.get("target"),"feedback":feedback},ensure_ascii=False)
    async def generate():
        model=asyncio.create_task(stream_model_reply(prompt,original,stream.feed))
        async def watch():
            while is_active():
                await asyncio.sleep(.2)
            model.cancel()
        watcher=asyncio.create_task(watch())
        try:
            await model
        finally:
            watcher.cancel()
            await asyncio.gather(watcher,return_exceptions=True)
    try:
        asyncio.run(generate())
        capture["raw"]=stream.raw[:65536]
        raw=json.loads(stream.raw)
        merged,target=apply_patch(patch_context["draft"],raw,patch_context["fact"])
        if patch_context.get("target") and target!=patch_context["target"]:
            raise ValueError("PATCH_SCOPE_MISMATCH")
        capture["patch_target"]=target
        return "MODEL_REPLIED",Candidate(text=merged,evidence=[""],concerns=[])
    except ModelServiceError as e:
        return e.code,e.safe_message
    except (ValueError,TypeError,KeyError):
        return "OUTPUT_SCHEMA_INVALID","本次补充未能安全写入目标条目，上一稿未改变，请重试。"


def _generate_rewrite(state):
    from app import db
    run = state["run_id"]
    prepared = state["prepared"]
    row, shortcut_ids, instruction, jd, mode, model_input, boundaries, recoverable = (
        prepared[k] for k in ("row", "shortcut_ids", "instruction", "jd", "mode", "model_input", "boundaries", "recoverable")
    )
    started = time.monotonic()
    def is_active():
        with db() as conn:
            current = run_row(conn, run)
            return current["status"] == "running" and current["generation"] == row["generation"]

    first_delta_ms = None

    def publish(delta):
        nonlocal first_delta_ms
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = run_row(conn, run)
            if current["status"] != "running" or current["generation"] != row["generation"]:
                raise asyncio.CancelledError
            event(conn, run, "running", "MODEL_TOKEN", generation=row["generation"], event_type="token_delta", delta=delta)

            if first_delta_ms is None:
                first_delta_ms = int((time.monotonic() - started) * 1000)

    retryable = {
        "OUTPUT_SCHEMA_INVALID", "OUTPUT_PROTOCOL_MISMATCH", "OUTPUT_UNIT_MISMATCH",
        "OUTPUT_EVIDENCE_MISMATCH", "OUTPUT_FIXED_LINE", "OUTPUT_LINE_COUNT", "OUTPUT_LIST_MARKER",
        "OUTPUT_LIST_INDENT", "OUTPUT_BLANK_LINE", "OUTPUT_EMPTY_ITEM", "MODEL_OUTPUT_TRUNCATED",
        "MODEL_STREAM_INCOMPLETE",
    }
    findings = []
    retry_count = 0
    attempt_instruction = instruction
    partial_fallback = None
    while True:
        capture = {}
        from rewrite_policy import temperature, settings_for
        from context_engine import context_metrics
        metrics = {"stage":"optimize" if prepared.get("optimized") else "protocol_retry" if retry_count else "generate"}
        metric_token = context_metrics.set(metrics)
        temp = .25 if prepared.get("patch_context") else settings_for(shortcut_ids, row["instruction"], "optimize" if prepared.get("optimized") else "generate") if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION else None
        token = temperature.set(temp)
        try:
            if prepared.get("fact_workflow"):
                from fact_workflow import run as fact_run
                from model_service import ModelServiceError
                from langchain_core.exceptions import OutputParserException
                try:
                    outcome=fact_run(model_input,shortcut_ids,prepared["evaluation_goal"],jd if mode=="targeted" else "",is_active)
                    capture["fact_results"]=outcome["results"]
                    capture["fact_workflow"]=True
                    result=Candidate(text=outcome["candidate"],evidence=[u["text"] for u in outcome["plans"]][:40],concerns=[])
                    reason="MODEL_REPLIED"
                    if not is_active():return {}
                    # Publish only the selected final candidate, never worker drafts.
                    if not unchanged_text(model_input,result.text):publish(result.text)
                except (ModelServiceError,ValueError,OutputParserException,KeyError,TypeError) as exc:
                    reason=getattr(exc,"code","OUTPUT_SCHEMA_INVALID")
                    result="本轮事实驱动优化未完成，原文未修改，请重试。"
            elif prepared.get("patch_context"):
                reason,result=generate_fact_patch(model_input,prepared["patch_context"],publish,is_active,capture,prepared.get("patch_feedback",""))
            else:
                reason, result = rewrite_candidate(
                model_input, attempt_instruction, jd if mode == "targeted" else None, publish, is_active,
                capture=capture,
                **({"rephrase_only":True} if prepared.get("direct_rephrase") else {}),
                **({"concise_only":True} if prepared.get("direct_concise") else {}),
                **({"template": row["prompt_template_version"]}
                   if row["prompt_template_version"] != PROMPT_TEMPLATE_VERSION else {}),
            )
        finally:
            temperature.reset(token)
            context_metrics.reset(metric_token)
        free_draft = row["prompt_template_version"] >= FREE_DRAFT_VERSION
        if reason == "MODEL_REPLIED" and boundaries and row["prompt_template_version"] == EVALUATED_DRAFT_VERSION:
            # Selection is page-scoped. An exact known neighboring fragment is
            # not editable evidence on this page, even if the model emits it.
            for fragment,joined in boundaries:
                if fragment != joined and joined in result.text:
                    result.text=result.text.replace(joined,fragment)
        if reason == "MODEL_REPLIED" and boundaries and not free_draft:
            protected = {fragment for fragment, _ in boundaries}
            original_lines = model_input.splitlines()
            revised_lines = result.text.splitlines()
            if len(original_lines) == len(revised_lines):
                result.text = "\n".join(before if before in protected else after
                                        for before, after in zip(original_lines, revised_lines))
        findings = []
        evaluated = row["prompt_template_version"] == EVALUATED_DRAFT_VERSION
        evaluation = None
        if reason == "MODEL_REPLIED" and not evaluated and (not free_draft or len(model_input.splitlines()) == 1) and (mismatch := structure_mismatch(model_input, result.text)):
            reason, result = "OUTPUT_UNIT_MISMATCH", mismatch[1]
        if reason == "MODEL_REPLIED":
            if evaluated and prepared.get("optimized") and state.get("chain_fallback") and not prepared.get("patch_context") and not prepared.get("direct_concise"):
                from rewrite_goals import merge_approved
                prior=state["chain_fallback"]
                if prior.get("evaluation",{}).get("semantic_verified"):
                    result.text=merge_approved(prior["result"].text,result.text,prior["evaluation"].get("semantic_review",{}).get("unit_reviews",[]))
            if evaluated:
                findings,evaluation = evaluate_draft("\n".join([model_input,*[f["text"] for f in prepared.get("confirmed_facts",[])]]),result,shortcut_ids)
                if capture.get("invalid_evidence_count"):
                    findings.append({"code":"MODEL_CONCERNS","values":["部分引用无法定位，未作为证据使用。"]})
            else:
                review = free_draft_findings if free_draft else review_findings
                findings = review(model_input, result, shortcut_ids)
            if capture and capture.get("partial"):
                missing = capture.get("missing_units")
                message = ("模型未返回 " + "、".join(missing) + "；对应条目保留原文，其他建议仍可核对。"
                           if missing else "已保留可核对的段落，未核验段落已隔离。")
                findings.insert(0, {"code":"DRAFT_PARTIAL","values":[message]})
        unchanged = reason == "MODEL_REPLIED" and unchanged_text(model_input, result.text)
        retry_reason = reason
        if reason == "MODEL_REPLIED" and not evaluated and (free_draft or result.unit_ids):
            if findings:
                retry_reason = findings[0]["code"]
            elif unchanged:
                retry_reason = "NO_TEXT_CHANGE"
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = run_row(conn, run)
            if current["status"] != "running" or current["generation"] != row["generation"]:
                audit(conn, row, "generate_candidate", "stale_attempt_rejected", started)
                return {}
            if recoverable or retry_reason != "MODEL_REPLIED" or prepared.get("fact_workflow"):
                diagnostic = {"generation": row["generation"], "reason": retry_reason,
                              "source": model_input, "section_title": row["section_title"],
                              "review_codes": [item["code"] for item in findings], **capture}
                conn.execute("""INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason)
                                VALUES(?,?,'rewrite_diagnostic',?,'recorded',0,?)""",
                             (run, row["generation"], json.dumps(diagnostic), retry_reason))
            try:
                bound(conn, current)
            except HTTPException as exc:
                audit(conn, row, "generate_candidate", "source_changed", started)
                fail(conn, row, str(exc.detail), "简历来源或版本已变化，请重新选择。")
                return {}
            audit(conn, row, "generate_candidate", retry_reason.lower(), started,
                  first_delta_ms=first_delta_ms, retry_count=retry_count,
                  prompt_template_version=row["prompt_template_version"], temperature=temp, context_budget=metrics)
            if prepared.get("direct_rephrase") or (capture and capture.get("partial") and not capture.get("missing_units")) or retry_count or prepared.get("optimized") or row["prompt_template_version"] < 5 or not (
                reason in retryable or retry_reason != reason
            ):
                break
            if capture.get("missing_units") and reason == "MODEL_REPLIED":
                partial_fallback = (result, findings, unchanged)
            conn.execute("UPDATE runs SET generation=generation+1 WHERE id=?", (run,))
            row = run_row(conn, run)
            checkpoint(conn, row, "running", "generate_candidate", "MODEL_RETRYING",
                       previous_reason=retry_reason, retry_count=1)
        retry_count += 1
        first_delta_ms = None
        started = time.monotonic()
        attempt_instruction = instruction + (
            "\n本次是重新生成。只交付合法 JSON，逐条复核正文及逐字证据，"
            "保留已有事实边界，重组表达，不补写缺乏证据的事实。"
        )
        if capture.get("missing_units"):
            attempt_instruction += "上一稿缺少以下 ID：" + "、".join(capture["missing_units"]) + "。请完整返回每个 ID，无法安全改写则保留其正文。"
        if free_draft:
            attempt_instruction += "每个段落的引用应覆盖段内全部技术、职责和数据。"
        else:
            attempt_instruction += "复核 ID 顺序与原条目格式。evidence 直接使用本次输入的有效原文条目 ID，不重抄或改写引用。"
        if retry_reason in {"INSUFFICIENT_REWRITE", "NO_TEXT_CHANGE"}:
            attempt_instruction += (
                "上一稿过于接近原文。逐条改变主句和信息顺序，例如把已交付的功能"
                "或本人承担的动作提到前面，再写技术与用途。即使没有量化数据也要重写正文，"
                "补证提示不能代替成稿。"
            )
        if free_draft and any(item["code"] == "CONTRIBUTION_TARGET_MISSED" for item in findings):
            attempt_instruction += "保证每项能力涉及的技术、动作和使用场景写在对应的同一个条目中。"
        if any(item["code"] == "CONCISE_TARGET_MISSED" for item in findings):
            attempt_instruction += "上一稿没有缩短。删去重复修饰和冗余背景，使用主动动词，正文须比原文更短。"
        if any(item["code"] == "CONTRIBUTION_TARGET_MISSED" for item in findings):
            attempt_instruction += "上一稿重复使用‘本人’，应以有依据的具体职责、对象和做法体现贡献。"
    if reason != "MODEL_REPLIED" and partial_fallback is not None:
        result, findings, unchanged = partial_fallback
        reason = "MODEL_REPLIED"
    return {"generated": {"row": dict(row), "reason": reason, "result": result, "findings": findings, "unchanged": unchanged, "free_draft": free_draft, "evaluation": evaluation}}


def _evaluate_chain(state):
    """Independent semantic reviewer for V8, with one bounded feedback cycle."""
    from app import db
    from rewrite_policy import semantic_review, settings_for
    from model_service import ModelServiceError
    generated = state.get("generated")
    prepared = state["prepared"]
    if not generated or generated["row"]["prompt_template_version"] != EVALUATED_DRAFT_VERSION:
        return {"chain_action":"publish"}
    row = generated["row"]
    fallback = state.get("chain_fallback")
    if generated["reason"] != "MODEL_REPLIED":
        if fallback:
            return {"generated":{**fallback,"row":row},"chain_action":"publish"}
        return {"chain_action":"publish"}
    result = generated["result"]
    with db() as conn:
        current = run_row(conn,row["id"])
        if current["status"] != "running" or current["generation"] != row["generation"]:
            return {"chain_action":"end"}
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current=run_row(conn,row["id"])
        if current["status"]!="running" or current["generation"]!=row["generation"]:
            return {"chain_action":"end"}
        event(conn,row["id"],"running","SEMANTIC_REVIEW",generation=row["generation"])
    from context_engine import context_metrics
    metrics = {}
    metric_token = context_metrics.set(metrics)
    try:
        with db() as conn:
            excluded_questions=sorted(_question_states(conn,row["id"]))
        review = semantic_review(prepared["model_input"],result.text,prepared["evaluation_goal"],[] if prepared.get("patch_context") else prepared["shortcut_ids"], confirmed_facts=prepared.get("confirmed_facts",[]), jd=prepared["jd"] if prepared["mode"]=="targeted" else None, excluded_questions=excluded_questions)
    except (ModelServiceError, ValueError, KeyError, TypeError):
        review = {"fact_status":"uncertain","goal_status":"revise","feedback":["独立语义审核未完成，候选需人工核对。"],"unavailable":True}
    finally:
        context_metrics.reset(metric_token)
    evaluation = {**(generated.get("evaluation") or {}),"semantic_verified":review["fact_status"]=="consistent",
                  "semantic_review":review,"review_temperature":settings_for(prepared["shortcut_ids"],prepared["instruction"],"evaluate")}
    findings = list(generated["findings"])
    if review["fact_status"] == "consistent":
        findings = [item for item in findings if item["code"] != "MODEL_CONCERNS"]
        with db() as conn:
            skipped = _question_states(conn,row["id"])
        confirmed=prepared.get("confirmed_facts",[])
        evaluation["source_gaps"] = [q for q in review.get("source_gaps",[]) if q not in skipped and not any(q in f["text"] for f in confirmed)] if review["goal_status"]=="met" and not prepared.get("patch_context") and not row["parent_suggestion"] else []
    if review["fact_status"] != "consistent":
        findings.append({"code":"MODEL_CONCERNS","values":review["feedback"] or ["事实一致性尚未确认。"]})
    if prepared.get("direct_rephrase"):
        evaluation["source_gaps"]=[]
        from rewrite_goals import rephrase_copy_feedback
        copy_feedback=rephrase_copy_feedback(prepared["model_input"],result.text)
        if copy_feedback:
            review={**review,"goal_status":"revise","feedback":list(dict.fromkeys(review.get("feedback",[])+copy_feedback))}
            evaluation["semantic_review"]=review
            evaluation["source_gaps"]=[]
    if prepared.get("direct_concise"):
        from rewrite_goals import concise_length
        evaluation["source_gaps"]=[]
        before_length=concise_length(prepared["model_input"])
        after_length=concise_length(result.text)
        evaluation["concise_lengths"]={"before":before_length,"after":after_length}
        if after_length>=before_length and not generated["unchanged"]:
            notice="正文未缩短；删除重复措辞，保留职责、技术与结果，不新增总结。"
            findings.append({"code":"CONCISE_TARGET_MISSED","values":[notice]})
            review={**review,"goal_status":"revise","feedback":list(dict.fromkeys(review.get("feedback",[])+[notice]))}
            evaluation["semantic_review"]=review
    if review["goal_status"] != "met":
        findings.append({"code":"INSUFFICIENT_REWRITE","values":review["feedback"] or ["未达到本轮写作目标。"]})
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current=run_row(conn,row["id"])
        if current["status"]!="running" or current["generation"]!=row["generation"]:
            return {"chain_action":"end"}
        try:
            bound(conn,current)
        except HTTPException as exc:
            fail(conn,row,str(exc.detail),"简历来源或版本已变化，请重新选择。")
            return {"chain_action":"end"}
        audit(conn,row,"evaluate_context","recorded",time.monotonic(),context_budget=metrics)
        # Persist review for later retries and follow-up rounds; not in general process logs.
        conn.execute("INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason) VALUES(?,?, 'semantic_evaluator',?, 'recorded',0,?)",
                     (row["id"],row["generation"],json.dumps(review,ensure_ascii=False),review["fact_status"]))
        # Layout is independent of generation quality; only validate at publish.
        retry = (not prepared.get("direct_rephrase") and not prepared.get("fact_workflow") and not prepared.get("optimized") and not review.get("unavailable")
                 and row["generation"]==prepared["row"]["generation"]
                 and (review["goal_status"]=="revise" or review["fact_status"]=="conflict" or (generated["unchanged"] and not prepared.get("direct_concise")) or any(f["code"] == "UNSUPPORTED_TERMS" for f in findings)))
        revised={**generated,"findings":findings,"evaluation":evaluation}
        if retry:
            passed=[{"id":u["id"],"quote":u["candidate_quote"]} for u in review.get("unit_reviews",[]) if u["status"] in {"met","retain"}]
            feedback = (["保留已达成条目的原候选正文，不重写："+json.dumps(passed,ensure_ascii=False)] if passed and not prepared.get("direct_concise") else []) + review["feedback"] + (["候选与原文仅有空白或折行变化；重组实际句子表达，保留事实。"] if generated["unchanged"] else [])
            feedback += ["核对候选中新出现的数字或职责词："+ "、".join(f["values"]) for f in findings if f["code"]=="UNSUPPORTED_TERMS"]
            conn.execute("UPDATE runs SET generation=generation+1 WHERE id=?",(row["id"],))
            next_row=run_row(conn,row["id"])
            checkpoint(conn,next_row,"running","generate_candidate","MODEL_RETRYING",previous_reason="EVALUATOR_FEEDBACK",retry_count=1)
            from context_engine import PARENT_MARKER, PARENT_END
            base_instruction=prepared["instruction"]
            if PARENT_MARKER in base_instruction and PARENT_END in base_instruction:
                prefix,rest=base_instruction.split(PARENT_MARKER,1)
                _,suffix=rest.split(PARENT_END,1)
                base_instruction=prefix+suffix
            return {"generated":revised,"chain_fallback":revised,"chain_action":"optimize",
                    "prepared":{**prepared,"row":dict(next_row),"optimized":True,"patch_feedback":"；".join(feedback),
                                "instruction":base_instruction+("\n上一份候选稿仅复制原文，本次从原文重新构思句子，不复用失败稿。每条可优化的内容先找动作、问题、方法、结果，再重新组织成自然表达；不要只换空格、标点或连接词。\n" if generated["unchanged"] else "\n基于上一份候选稿，仅针对评价反馈修改，不改变原文事实。\n")
                                +json.dumps({"feedback":feedback},ensure_ascii=False)
                                +("" if generated["unchanged"] else PARENT_MARKER+result.text+PARENT_END)}}
        if fallback and fallback.get("evaluation",{}).get("semantic_verified"):
            old_units=fallback["evaluation"].get("semantic_review",{}).get("unit_reviews",[])
            new_units=review.get("unit_reviews",[])
            quality=lambda rows:sum(u.get("status") in {"met","retain"} for u in rows)
            old_review=fallback["evaluation"].get("semantic_review",{})
            old_len=fallback["evaluation"].get("concise_lengths",{}).get("after")
            new_len=evaluation.get("concise_lengths",{}).get("after")
            prefer_shorter=(prepared.get("direct_concise") and old_len is not None and new_len is not None
                            and old_len<new_len and not (review["goal_status"]=="met" and old_review.get("goal_status")!="met"))
            if review["fact_status"]!="consistent" or prefer_shorter or (not prepared.get("direct_concise") and old_units and new_units and quality(new_units)<quality(old_units)):
                revised={**fallback,"row":row}
        return {"generated":revised,"chain_action":"publish"}


ADVISORY_FINDINGS = {"INSUFFICIENT_REWRITE", "CONCISE_TARGET_MISSED", "CONTRIBUTION_TARGET_MISSED", "PDF_LAYOUT_UNSAFE"}
FACT_REVIEW_FINDINGS = {"MODEL_CONCERNS", "UNSUPPORTED_TERMS", "UNSUPPORTED_LINE_QUANTITIES"}


def _publish_rewrite(state):
    from app import db
    run = state["run_id"]
    prepared, generated = state["prepared"], state["generated"]
    row, reason, result, findings, unchanged, free_draft = (
        generated[k] for k in ("row", "reason", "result", "findings", "unchanged", "free_draft")
    )
    filename, section, shortcut_ids, original, model_input, boundaries = (
        prepared[k] for k in ("filename", "section", "shortcut_ids", "original", "model_input", "boundaries")
    )
    if reason == "MODEL_REPLIED" and not unchanged and row["prompt_template_version"] != EVALUATED_DRAFT_VERSION:
        with db() as conn:
            current=run_row(conn,run)
            if current["status"]=="running" and current["generation"]==row["generation"]:
                event(conn,run,"running","PDF_LAYOUT_CHECK",generation=row["generation"])
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = run_row(conn, run)
        if current["status"] != "running" or current["generation"] != row["generation"]:
            return {}
        try:
            bound(conn, current)
        except HTTPException as error:
            fail(conn, current, str(error.detail), "简历来源或版本已变化，请重新选择。")
            return {}
        if reason != "MODEL_REPLIED":
            fail(conn, row, reason, result)
            return {}
        if not unchanged and not findings and row["prompt_template_version"] != EVALUATED_DRAFT_VERSION:
            try:
                if free_draft and (boundaries or model_input != rewrite_source(section, filename, row["prompt_template_version"])):
                    raise LayoutError("成稿涉及跨页原句，原位精简版需保留该句并按页写回。")
                plan = pdf_plan(conn, row, result.text)
                if plan and generated.get("evaluation") is not None:
                    generated["evaluation"]["layout_adjustment"] = {
                        "font_fallback": any(op.get("font_fallback") for op in plan),
                        "size_adjusted": any(op.get("size_adjusted") for op in plan)}
            except (LayoutError, RuntimeError, ValueError) as error:
                findings.append({"code": "PDF_LAYOUT_UNSAFE", "values": [
                    str(error) if isinstance(error, LayoutError) else "无法生成可靠的 PDF 替换预览。"
                ]})
        # Writing quality is a recommendation; the user, not the evaluator, decides whether to accept it.
        blocking = [f for f in findings if f["code"] not in ADVISORY_FINDINGS] if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION else findings
        state = "unchanged" if unchanged else "needs_review" if blocking else "pending"
        status = "needs_review" if state == "needs_review" else "succeeded"
        if state == "needs_review":
            codes = {finding["code"] for finding in findings}
            if "DRAFT_PARTIAL" in codes:
                reason = "DRAFT_PARTIAL"
            else:
                reason = next(iter(codes)) if len(codes) == 1 and codes <= {
                    "INSUFFICIENT_REWRITE", "PDF_LAYOUT_UNSAFE",
                } else "UNVERIFIED_FACTS"
        else:
            reason = "NO_TEXT_CHANGE" if unchanged else "SUGGESTION_READY"
        # Terminal output and evidence are session-scoped. Logs contain codes only.
        audit(conn, row, "validate_candidate", "verified" if state == "pending" else state, time.monotonic(),
              decision=reason, checks=[finding["code"] for finding in findings])
        message_id = uuid.uuid4().hex
        conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)", (message_id, row["session_id"], run, "assistant", result.text))
        conn.execute("INSERT INTO rewrite_suggestions VALUES(?,?,?,?,?,NULL)",
                     (run, message_id, original, result.text, state))
        audit(conn, row, "publish_suggestion", "succeeded", time.monotonic(), suggestion_id=run)
        metric_hints = [f"第 {unit.removeprefix('line-')} 行：{hint}"
                        for unit, hint in list(result.metric_hints.items())[:2]] if "quantify" in shortcut_ids else []
        checkpoint(conn, row, status, "publish_suggestion", reason, evidence=[q for q in result.evidence if q.strip()] if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION else result.evidence, review_findings=findings,
                   metric_hints=metric_hints, paragraph_evidence=result.paragraph_evidence,
                   **({"evaluation": generated["evaluation"]} if generated.get("evaluation") else {}),
                   **({"comparison_before": model_input} if model_input != original else {}))
    return {}


def execute(run):
    from agent_runtime import execute_graph
    execute_graph(run)


def structured_import_ready(conn, source):
    row=conn.execute("SELECT format,pages,text_pages FROM artifacts WHERE run_id=?",(source,)).fetchone()
    return bool(row and (row["format"]!="pdf" or (row["pages"] and row["text_pages"]==row["pages"])))


def reflowed(sections):
    return any("reflow_regions" in s for s in sections)


def reflow_for_version(conn, source, blocks, sections):
    from app import PDF_LOCK
    with PDF_LOCK:
        raw, mapping = reflow_document(source_pdf(conn, source), blocks, sections)
    for section in sections:
        section.pop("pdf_plan", None)
        section["reflow_regions"] = mapping[section["id"]]
        section["reflow_style_version"] = 1
    return raw


def display_sections(sections):
    output=[]
    for item in sections:
        section={key:value for key,value in item.items() if key not in {"pdf_plan","reflow_regions","reflow_style_version","presentation","structured_text"}}
        regions=item.get("reflow_regions")
        if regions is not None:
            section.update(regions=regions,body_regions=regions,page=regions[0]["page"] if regions else None,native_replacement=True)
        else:
            section["native_replacement"]="pdf_plan" in item
        output.append(section)
    return output


@router.get("/{session}/sources/{source}")
def document(session: str, source: str, actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        owns_session(conn, actor, session)
        filename, linked, sections, blocks = load_document(conn, session, source)
        original_sections = group_blocks(blocks)
        indexed = {(s["id"], tuple(s["anchors"])): s for s in original_sections}
        if linked:
            indexed = {**{(s["id"], tuple(s["anchors"])): s for s in group_blocks(blocks, legacy=True)}, **indexed}
            original_sections = [
                indexed[key] for section in sections
                if (key := (section["id"], tuple(section.get("anchors", [])))) in indexed
            ]
        visible=display_sections(sections)
        semantic=None
        try:
            if not structured_import_ready(conn,source): raise LayoutError("原 PDF 含未识别页面。")
            semantic=structured_model(blocks,sections,pdf=filename.lower().endswith((".pdf",".docx")))
            web=html_document(semantic)
        except LayoutError:
            web=None
        return {"source_id": source, "version": linked["active_version"] if linked else 0,
                "structured_html":web, "structured_document":semantic,
                "layout_mode":"structured" if structured(sections) else "reflow" if reflowed(sections) else "original",
                "sections": visible, "original_sections": original_sections,
                "chunks": build_business_chunks(visible)}


@router.get("/{session}/sources/{source}/pdf/{version}")
def version_pdf(session: str, source: str, version: int, actor: Actor = Depends(current_user)):
    from app import db, PDF_LOCK
    with db() as conn:
        owns_session(conn, actor, session)
        filename, linked, _, blocks = load_document(conn, session, source)
        stored = conn.execute("SELECT sections FROM rewrite_versions WHERE source_id=? AND version=?",
                              (source, version)).fetchone()
        if not linked or not stored:
            raise HTTPException(404, "VERSION_UNAVAILABLE")
        stored_sections=json.loads(stored["sections"])
        plans = [section["pdf_plan"] for section in stored_sections if section.get("pdf_plan")]
        pdf_bytes = source_pdf(conn, source)
        if not pdf_bytes and not structured(stored_sections):
            raise HTTPException(404, "PREVIEW_UNAVAILABLE")
    if structured(stored_sections):
        try:
            output=structured_pdf(structured_model(blocks,stored_sections,pdf=filename.lower().endswith((".pdf",".docx"))))
        except LayoutError as exc:
            raise HTTPException(503,"STRUCTURED_EXPORT_UNAVAILABLE") from exc
        return Response(output,media_type="application/pdf",headers={"Cache-Control":"no-store"})
    with PDF_LOCK:
        renderer = reflow_document if any(s.get("reflow_style_version") == 1 for s in stored_sections) else legacy_reflow_document
        output=renderer(pdf_bytes,blocks,stored_sections)[0] if reflowed(stored_sections) else render(pdf_bytes,plans)
        return Response(output, media_type="application/pdf",
                        headers={"Cache-Control": "no-store"})


@router.post("/{session}/runs", status_code=202)
def create_run(session: str, body: RewriteRequest, background: BackgroundTasks, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    from app import db, replay
    shortcut_ids = list(dict.fromkeys(body.shortcut_ids))
    if any(item not in SHORTCUT_TEMPLATES[FREE_DRAFT_VERSION] for item in shortcut_ids):
        raise HTTPException(422, "UNKNOWN_SHORTCUT")
    text = body.text.strip()
    instruction, inline_jd = split_jd(text)
    jd = (body.jd or "").strip() or inline_jd
    mode = "targeted" if jd or "tailor_to_job" in shortcut_ids or TARGETED_REQUEST.search(instruction) else "general"
    if body.confirmed_fact and (not body.parent_suggestion or not body.confirmed_fact.strip() or body.fit_to_pdf):
        raise HTTPException(422, "CONFIRMED_FACT_REQUIRES_PARENT")
    if not text and not shortcut_ids:
        raise HTTPException(422, "INSTRUCTION_REQUIRED")
    # Preserve the old fingerprint for text-only retries created before migration.
    frozen = body.model_copy(update={"shortcut_ids": shortcut_ids})
    scope, key, fingerprint = f"rewrite:{session}", str(idempotency_key), digest(
        frozen.model_dump_json(exclude=({"shortcut_ids"} if not shortcut_ids else set())
                               | ({"fit_to_pdf"} if not body.fit_to_pdf else set())
                               | ({"confirmed_fact"} if not body.confirmed_fact else set()))
    )
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_session(conn, actor, session)
        existing = replay(conn, scope, key, fingerprint)
        if existing:
            return existing
        filename, linked, sections, _ = load_document(conn, session, body.source_id)
        section = selected_section(sections, body.section_id)
        if not section["confirmed"] and not body.confirmed:
            raise HTTPException(422, "SECTION_CONFIRMATION_REQUIRED")
        if body.version != (linked["active_version"] if linked else 0):
            raise HTTPException(409, "VERSION_CONFLICT")
        confirmed_facts = []
        if body.parent_suggestion:
            parent = run_row(conn, body.parent_suggestion, session)
            if parent["source_id"] != body.source_id or parent["section_id"] != body.section_id or not conn.execute(
                "SELECT 1 FROM rewrite_suggestions WHERE id=?", (body.parent_suggestion,)
            ).fetchone():
                raise HTTPException(409, "PARENT_SCOPE_MISMATCH")
            if parent["base_version"] != body.version:
                prior = conn.execute("SELECT applied_version FROM rewrite_suggestions WHERE id=?",(body.parent_suggestion,)).fetchone()
                if not prior or prior["applied_version"] != body.version:
                    raise HTTPException(409,"VERSION_CONFLICT")
            fact_row = conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name='confirmed_rewrite_facts' ORDER BY id DESC LIMIT 1", (body.parent_suggestion,)).fetchone()
            if fact_row:
                confirmed_facts = json.loads(fact_row[0])
            if not jd and parent["effective_mode"] == "targeted" and not re.search(r"通用优化|不结合岗位|不看JD",text,re.I):
                jd = parent["jd"]
                if jd:
                    mode = "targeted"
        if body.confirmed_fact:
            confirmed_facts.append({"text":body.confirmed_fact.strip(),"source":"user_confirmation"})
        if sum(len(f["text"]) for f in confirmed_facts) > 4000:
            raise HTTPException(422, "CONFIRMED_FACT_LIMIT")
        if body.fit_to_pdf and not body.parent_suggestion:
            raise HTTPException(422, "PARENT_SCOPE_MISMATCH")
        logical_source = rewrite_source(section, filename, PROMPT_TEMPLATE_VERSION)
        preserve_structure = len(logical_source.splitlines()) > 1 or bool(LIST_PREFIX.match(logical_source))
        template = (RECOVERABLE_DRAFT_VERSION if FREE_DRAFT_GOALS.intersection(shortcut_ids)
                    and not body.fit_to_pdf and not preserve_structure else PROMPT_TEMPLATE_VERSION)
        if not body.fit_to_pdf and (confirmed_facts or os.getenv("XINGLV_REWRITE_POLICY", "evaluated") != "legacy"):
            template = EVALUATED_DRAFT_VERSION
        run, trace = uuid.uuid4().hex, uuid.uuid4().hex
        conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,0)", (run, session, trace, "resume_section_rewrite", "queued", 1, "ACCEPTED"))
        conn.execute("""INSERT INTO rewrite_runs(run_id,source_id,section_id,section_title,base_version,
                     section_hash,instruction,jd,parent_suggestion,shortcut_ids,prompt_template_version,effective_mode)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (run, body.source_id, body.section_id, section["title"], body.version, digest(section["text"]),
                      text, jd, body.parent_suggestion, json.dumps(shortcut_ids), template, mode))
        if confirmed_facts:
            conn.execute("INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason) VALUES(?,1,'confirmed_rewrite_facts',?,'recorded',0,'USER_CONFIRMED')", (run,json.dumps(confirmed_facts,ensure_ascii=False)))
        display_text = text + ("\n补充事实："+body.confirmed_fact.strip() if body.confirmed_fact else "")
        conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)", (run, session, run, "user", display_text))
        result = checkpoint(conn, run_row(conn, run), "queued", "bind_section", "ACCEPTED")
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, key, fingerprint, json.dumps(result)))
    background.add_task(execute, run)
    return result


@router.get("/{session}/runs/{run}")
def run_snapshot(session: str, run: str, actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        owns_session(conn, actor, session)
        row = run_row(conn, run, session)
        return {key: row[key] for key in ("id", "status", "reason", "generation", "trace_id", "effective_mode", "jd_requested", "jd_action")}


@router.get("/{session}/runs/{run}/diagnostics")
def run_diagnostics(session: str, run: str, actor: Actor = Depends(current_user)):
    from app import db
    from fastapi.responses import JSONResponse

    with db() as conn:
        owns_session(conn, actor, session)
        row = run_row(conn, run, session)
        attempts = conn.execute(
            "SELECT input_ref FROM nodes WHERE run_id=? AND name='rewrite_diagnostic' ORDER BY id", (run,)
        )
        budgets = [json.loads(n["input_ref"]).get("context_budget") for n in conn.execute("SELECT input_ref FROM nodes WHERE run_id=? AND name IN ('generate_candidate','evaluate_context') ORDER BY id", (run,))]

        return JSONResponse({"run_id": run, "section_id": row["section_id"],
                             "source_version": row["base_version"], "reason": row["reason"],
                             "attempts": [json.loads(item["input_ref"]) for item in attempts], "context_budgets": [b for b in budgets if b]},
                            headers={"Cache-Control": "no-store"})


@router.get("/{session}/runs/{run}/events")
def run_events(session: str, run: str, last_event_id: int = Header(default=0), actor: Actor = Depends(current_user)):
    from app import db
    run_snapshot(session, run, actor)

    async def stream():
        cursor = last_event_id
        heartbeat = 0.0
        while True:
            with db() as conn:
                conn.execute("BEGIN")
                if not session_actor(conn, actor.token_digest):
                    return
                rows = conn.execute("SELECT id,payload FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT 100",
                                    (run, cursor)).fetchall()
                status = run_row(conn, run, session)["status"]
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\ndata: {row['payload']}\n\n"
            if not rows:
                if status not in {"queued", "running", "waiting_input"}:
                    return
                if time.monotonic() >= heartbeat:
                    yield ": heartbeat\n\n"
                    heartbeat = time.monotonic() + 10
                await asyncio.sleep(.15)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("/{session}/runs/{run}/commands")
def run_command(session: str, run: str, body: RunCommand, background: BackgroundTasks, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    from app import db, replay
    scope, key, fingerprint = "rewrite.run:" + run, str(idempotency_key), digest(body.model_dump_json())
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_session(conn, actor, session)
        row = run_row(conn, run, session)
        existing = replay(conn, scope, key, fingerprint)
        if existing:
            return existing
        retry_failed = body.action == "retry" and row["status"] == "failed"
        if row["generation"] != body.generation or (not retry_failed and
                (body.action == "retry" or row["status"] not in {"waiting_input", "running", "queued"})):
            raise HTTPException(409, "RUN_STATE_CHANGED")
        resuming = body.action != "cancel"
        if retry_failed:
            bound(conn, row)
            conn.execute("DELETE FROM messages WHERE run_id=? AND role='assistant'", (run,))
        elif resuming:
            waiting_for_jd = row["status"] == "waiting_input" and row["reason"] == "JD_REQUIRED"
            switching = body.action == "continue_general" and row["effective_mode"] == "targeted"
            if not (waiting_for_jd or switching):
                raise HTTPException(409, "RUN_STATE_CHANGED")
            jd = (body.jd or "").strip()
            if body.action == "supply_jd" and not jd:
                raise HTTPException(422, "JD_REQUIRED")
            bound(conn, row)
            conn.execute("UPDATE rewrite_runs SET jd=?,effective_mode=?,jd_action=? WHERE run_id=?",
                         (jd if body.action == "supply_jd" else None,
                          "targeted" if body.action == "supply_jd" else "general", body.action, run))
        elif row["status"] == "waiting_input":
            conn.execute("UPDATE rewrite_runs SET jd_action='cancel' WHERE run_id=?", (run,))
        conn.execute("UPDATE runs SET generation=generation+1 WHERE id=?", (run,))
        updated = run_row(conn, run)
        result = checkpoint(conn, updated, "queued" if resuming else "cancelled",
                            "bind_section" if resuming else "cancelled", body.action.upper())
        audit(conn, updated, body.action, "accepted", time.monotonic(), command_id=key)
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, key, fingerprint, json.dumps(result)))
    if resuming:
        background.add_task(execute, run)
    return result



def _question_states(conn,run):
    rows=conn.execute("""WITH RECURSIVE lineage(id) AS (SELECT ? UNION SELECT r.parent_suggestion FROM rewrite_runs r JOIN lineage l ON r.run_id=l.id WHERE r.parent_suggestion IS NOT NULL)
      SELECT n.input_ref FROM nodes n JOIN lineage l ON l.id=n.run_id WHERE n.name='rewrite_question_skip'""",(run,))
    return {json.loads(r[0])["question"] for r in rows}

class QuestionSkip(BaseModel):
    question: str = Field(min_length=1,max_length=240)

@router.get("/{session}/suggestions/{run}/questions")
def question_states(session:str,run:str,actor:Actor=Depends(current_user)):
    from app import db
    with db() as conn:
        owns_session(conn,actor,session)
        run_row(conn,run,session)
        return {"skipped":sorted(_question_states(conn,run))}

@router.post("/{session}/suggestions/{run}/questions")
def skip_question(session:str,run:str,body:QuestionSkip,actor:Actor=Depends(current_user)):
    from app import db
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn,actor);owns_session(conn,actor,session)
        row=run_row(conn,run,session)
        evt=conn.execute("SELECT payload FROM events WHERE run_id=? AND json_extract(payload,'$.evaluation.source_gaps') IS NOT NULL ORDER BY id DESC LIMIT 1",(run,)).fetchone()
        if not evt or body.question not in json.loads(evt[0]).get("evaluation",{}).get("source_gaps",[]):
            raise HTTPException(422,"UNKNOWN_QUESTION")
        if body.question not in _question_states(conn,run):
            conn.execute("INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason) VALUES(?,?,'rewrite_question_skip',?,'recorded',0,'SKIPPED')",(run,row["generation"],json.dumps({"question":body.question},ensure_ascii=False)))
        return {"skipped":sorted(_question_states(conn,run))}

@router.get("/{session}/suggestions/{run}")
def suggestion(session: str, run: str, actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        owns_session(conn, actor, session)
        row = run_row(conn, run, session)
        _, linked, _, _ = load_document(conn, session, row["source_id"])
        value = conn.execute("SELECT * FROM rewrite_suggestions WHERE id=?", (run,)).fetchone()
        if not value:
            raise HTTPException(404, "SUGGESTION_UNAVAILABLE")
        return {**dict(value), "section_id": row["section_id"], "source_id": row["source_id"],
                "base_version": row["base_version"], "version": linked["active_version"] if linked else 0,
                "instruction": row["instruction"] if row["jd_action"] != "continue_general" else "",
                "shortcut_ids": [item for item in json.loads(row["shortcut_ids"])
                                 if item != "tailor_to_job" or row["effective_mode"] == "targeted"]}


@router.get("/{session}/suggestions/{run}/pdf")
def candidate_pdf(session: str, run: str, layout_mode: Literal["original","structured"] | None = None, actor: Actor = Depends(current_user)):
    from app import db, PDF_LOCK
    with db() as conn:
        owns_session(conn,actor,session)
        row=run_row(conn,run,session)
        name,_,sections,blocks=bound(conn,row)
        item=conn.execute("SELECT proposed,state FROM rewrite_suggestions WHERE id=?",(run,)).fetchone()
        if not item or item["state"]!="pending":
            raise HTTPException(404,"PREVIEW_UNAVAILABLE")
        if layout_mode=="structured" or structured(sections):
            if not structured_import_ready(conn,row["source_id"]):
                raise HTTPException(409,"STRUCTURED_IMPORT_UNSAFE")
            selected=selected_section(sections,row["section_id"])
            selected["text"]=item["proposed"]
            selected["structured_text"]=True
            try:
                output=structured_pdf(structured_model(blocks,sections,pdf=name.lower().endswith((".pdf",".docx"))))
            except LayoutError as exc:
                raise HTTPException(503,"STRUCTURED_EXPORT_UNAVAILABLE") from exc
            return Response(output,media_type="application/pdf",headers={"Cache-Control":"no-store"})
        if not name.lower().endswith(".pdf"):
            raise HTTPException(404,"PREVIEW_UNAVAILABLE")
        use_reflow=reflowed(sections)
        plan=None
        raw=source_pdf(conn,row["source_id"])
        if not use_reflow:
            try:
                plan=pdf_plan(conn,row,item["proposed"])
            except (LayoutError,RuntimeError,ValueError) as exc:
                if row["prompt_template_version"] != EVALUATED_DRAFT_VERSION:
                    raise HTTPException(409,"PDF_LAYOUT_UNSAFE") from exc
                use_reflow=True
        if use_reflow:
            selected_section(sections,row["section_id"])["text"]=item["proposed"]
            try:
                output=reflow_for_version(conn,row["source_id"],blocks,sections)
            except (LayoutError,RuntimeError,ValueError) as exc:
                raise HTTPException(409,"PDF_REFLOW_FAILED") from exc
        else:
            plans=[s["pdf_plan"] for s in sections if s["id"]!=row["section_id"] and s.get("pdf_plan")]
            if plan:plans.append(plan)
            with PDF_LOCK:
                output=render(raw,plans)
        return Response(output,media_type="application/pdf",headers={"Cache-Control":"no-store"})


@router.post("/{session}/suggestions/{run}/commands")
def suggestion_command(session: str, run: str, body: SuggestionCommand, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    from app import db, replay
    scope, key, fingerprint = "rewrite.suggestion:" + run, str(idempotency_key), digest(body.model_dump_json(exclude={"layout_mode"} if body.layout_mode is None else set()))
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_session(conn, actor, session)
        row = run_row(conn, run, session)
        name, linked, sections, blocks = load_document(conn, session, row["source_id"])
        existing = replay(conn, scope, key, fingerprint)
        if existing:
            return existing
        item = conn.execute("SELECT * FROM rewrite_suggestions WHERE id=?", (run,)).fetchone()
        if not item:
            raise HTTPException(404, "SUGGESTION_UNAVAILABLE")
        version = linked["active_version"] if linked else 0
        section = selected_section(sections, row["section_id"], require_safe=body.action == "apply")
        if body.expected_version != version:
            raise HTTPException(409, "VERSION_CONFLICT")
        if body.action == "withdraw" and item["state"] in {"pending", "needs_review", "unchanged"}:
            state = "withdrawn"
        elif body.action == "apply" and (item["state"] == "pending" or (item["state"] == "needs_review" and row["prompt_template_version"] == EVALUATED_DRAFT_VERSION)):
            if version != row["base_version"] or digest(section["text"]) != row["section_hash"]:
                raise HTTPException(409, "VERSION_CONFLICT")
            if item["before_text"] != section["text"]:
                raise HTTPException(409, "VERSION_CONFLICT")
            model_input = rewrite_source(section, name, row["prompt_template_version"])
            if row["prompt_template_version"] < FREE_DRAFT_VERSION and not same_structure(model_input, item["proposed"]):
                raise HTTPException(409, "SUGGESTION_STATE_CHANGED")
            if unchanged_text(model_input, item["proposed"]):
                raise HTTPException(409, "NO_TEXT_CHANGE")
            proof = conn.execute(
                "SELECT payload FROM events WHERE run_id=? AND json_extract(payload,'$.reason') IN ('SUGGESTION_READY','INSUFFICIENT_REWRITE','PDF_LAYOUT_UNSAFE','UNVERIFIED_FACTS','DRAFT_PARTIAL') ORDER BY id DESC LIMIT 1",
                (run,),
            ).fetchone()
            proof_payload = json.loads(proof["payload"]) if proof else {}
            evidence = proof_payload.get("evidence")
            manual_fact_confirmation = False
            if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION:
                if not proof or evidence is None:
                    raise HTTPException(409, "SUGGESTION_STATE_CHANGED")
                codes = {f.get("code") for f in proof_payload.get("review_findings", [])}
                unresolved = codes - ADVISORY_FINDINGS
                if unresolved - FACT_REVIEW_FINDINGS:
                    raise HTTPException(409, "SUGGESTION_STATE_CHANGED")
                needs_fact_review = bool(unresolved or not proof_payload.get("evaluation",{}).get("semantic_verified"))
                if needs_fact_review and not body.confirm_facts:
                    raise HTTPException(409, "FACT_CONFIRMATION_REQUIRED")
                manual_fact_confirmation = needs_fact_review and body.confirm_facts
            if evidence is not None:
                free_draft = row["prompt_template_version"] >= FREE_DRAFT_VERSION
                review = (lambda original,candidate: evaluate_draft(original,candidate)[0]) if row["prompt_template_version"] == EVALUATED_DRAFT_VERSION else (free_draft_findings if free_draft else review_findings)
                if ((not free_draft and not same_structure(model_input, item["proposed"]))
                        or any(not quote.strip() or quote not in model_input for quote in evidence)
                        or (row["prompt_template_version"] == EVALUATED_DRAFT_VERSION and not manual_fact_confirmation and not proof_payload.get("evaluation", {}).get("semantic_verified"))
                        or (row["prompt_template_version"] != EVALUATED_DRAFT_VERSION and review(model_input, Candidate(text=item["proposed"], evidence=evidence, concerns=[])))):
                    raise HTTPException(409, "SUGGESTION_STATE_CHANGED")
            if body.layout_mode=="structured" or structured(sections):
                if not structured_import_ready(conn,row["source_id"]):
                    raise HTTPException(409,"STRUCTURED_IMPORT_UNSAFE")
                section["text"]=item["proposed"]
                section["structured_text"]=True
                try:
                    structured_model(blocks,sections,pdf=name.lower().endswith((".pdf",".docx")))
                except LayoutError as error:
                    raise HTTPException(409,"STRUCTURED_IMPORT_UNSAFE") from error
                activate_structured(sections)
            else:
                plan=None
                use_reflow = name.lower().endswith(".pdf") and reflowed(sections)
                if not use_reflow:
                    try:
                        plan = pdf_plan(conn, row, item["proposed"])
                    except (LayoutError, RuntimeError, ValueError) as error:
                        if row["prompt_template_version"] != EVALUATED_DRAFT_VERSION or not name.lower().endswith(".pdf"):
                            raise HTTPException(409,"PDF_LAYOUT_UNSAFE") from error
                        use_reflow=True
                section["text"]=item["proposed"]
                if use_reflow:
                    try:
                        reflow_for_version(conn,row["source_id"],blocks,sections)
                    except (LayoutError,RuntimeError,ValueError) as error:
                        raise HTTPException(409,"PDF_REFLOW_FAILED") from error
                elif plan is not None:
                    section["pdf_plan"]=plan
            if manual_fact_confirmation:
                audit(conn,row,"human_fact_confirmation","confirmed",time.monotonic(),suggestion_id=run)
            state = "applied"
        elif body.action == "undo" and item["state"] == "applied":
            if version != item["applied_version"] or section["text"] != item["proposed"]:
                raise HTTPException(409, "VERSION_CONFLICT")
            section["text"] = item["before_text"]
            previous = conn.execute("SELECT sections FROM rewrite_versions WHERE source_id=? AND version=?",
                                    (row["source_id"], row["base_version"])).fetchone()
            section.pop("pdf_plan",None)
            if previous:
                sections=json.loads(previous["sections"])
            else:
                for entry in sections:
                    entry.pop("reflow_regions",None)
                    entry.pop("reflow_style_version",None)
                    entry.pop("presentation",None)
                    entry.pop("structured_text",None)
            state = "undone"
        else:
            raise HTTPException(409, "SUGGESTION_STATE_CHANGED")
        if state in {"applied", "undone"}:
            resume = linked["resume_id"] if linked else str(uuid.uuid4())
            content = (structured_text(structured_model(blocks,sections,pdf=name.lower().endswith((".pdf",".docx")))) if structured(sections) else "\n\n".join((section_item["title"] + "\n" if section_item.get("has_heading") else "") + section_item["text"] for section_item in sections))
            version = write_version(conn, resume, version, name, content, exists=bool(linked), owner_user_id=actor.id)
            if not linked:
                conn.execute("INSERT INTO rewrite_documents VALUES(?,?)", (row["source_id"], resume))
            conn.execute("INSERT INTO rewrite_versions VALUES(?,?,?)", (row["source_id"], version, json.dumps(sections)))
        conn.execute("UPDATE rewrite_suggestions SET state=?,applied_version=? WHERE id=?",
                     (state, version if state == "applied" else item["applied_version"], run))
        result = {"id": run, "state": state, "version": version, **({"layout_mode":"structured" if structured(sections) else "reflow" if reflowed(sections) else "original"} if state in {"applied","undone"} else {})}
        event(conn, run, row["status"], state.upper(), suggestion_id=run, version=version)
        audit(conn, row, body.action, state, time.monotonic(), suggestion_id=run, command_id=key, new_version=version)
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, key, fingerprint, json.dumps(result)))
        return result
