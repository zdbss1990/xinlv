"""Durable chat runs using the existing SQLite event and checkpoint store."""
import asyncio
import json
import logging
import time
import uuid
from hashlib import sha256
from contextlib import nullcontext
from typing import Literal

from fastapi import Depends, APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from chat import Turn, model_messages, respond, source_row
from model_service import ModelServiceError, stream_chat_completion
from profiles import conversation_reply, interview_context
from workspace_routing import CONDITION_KEYS
from workspace_route_preview import score_route

from access import Actor, current_user, owns_session, record_user_message, require_active, session_actor

router = APIRouter(prefix="/api/chat")
LOG = logging.getLogger("uvicorn.error")
ACTIVE = {"queued", "waiting_input", "running", "paused"}
QUERY = """SELECT r.*, n.input_ref FROM runs r JOIN nodes n
           ON n.run_id=r.id AND n.name='chat_input'"""


class Command(BaseModel):
    action: Literal["pause", "resume", "stop"]
    generation: int


def get_run(conn, run, session=None):
    row = conn.execute(QUERY + " WHERE r.id=? AND (? IS NULL OR r.session_id=?)",
                       (run, session, session)).fetchone()
    if not row:
        raise HTTPException(404, "CHAT_RUN_UNAVAILABLE")
    return row


def publish(conn, row, status, reason, **fields):
    data = {"run_id": row["id"], "trace_id": row["trace_id"], "generation": row["generation"],
            "status": status, "reason": reason, **fields}
    event = conn.execute("INSERT INTO events(run_id,payload) VALUES(?,?)", (row["id"], json.dumps(data)))
    return {**data, "event_id": event.lastrowid}


def transition(conn, row, status, reason, **fields):
    conn.execute("UPDATE runs SET status=?,reason=? WHERE id=?", (status, reason, row["id"]))
    conn.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)", (row["id"], row["generation"], status))
    LOG.info("trace_id=%s run_id=%s generation=%s node=chat_runtime status=%s reason=%s",
             row["trace_id"], row["id"], row["generation"], status, reason)
    return publish(conn, row, status, reason, **fields)


def finish(conn, row, status, reason, reply, **fields):
    conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)",
                 (uuid.uuid4().hex, row["session_id"], row["id"], "assistant", reply))
    return transition(conn, row, status, reason, **fields)


def accept(session, request, key, actor, transaction=None, *, confirmed_switch=False):
    from app import db, replay
    text = request.text.strip()
    if not text:
        raise HTTPException(422, "请输入问题")
    scope = "chat_stream:" + session
    new_values = request.model_dump(exclude_none=True)
    conditions = new_values.get("conditions", {})
    if set(conditions) - CONDITION_KEYS.get(request.tag_id, set()):
        raise HTTPException(422, "UNSUPPORTED_WORKSPACE_CONDITIONS")
    if any(k in conditions for k in ("origin", "origin_point", "travel_mode", "commute_max_minutes")) and not all(k in conditions for k in ("origin", "travel_mode", "commute_max_minutes")):
        raise HTTPException(422, "INCOMPLETE_COMMUTE_FILTER")
    requested_tag = request.tag_id
    route_score = None
    # Preserve fingerprints of legacy requests and validate ownership before invoking the encoder.
    omitted = {name for name in ("tag_id", "conditions") if getattr(request, name) is None}
    fingerprint = sha256(request.model_dump_json(exclude=omitted).encode()).hexdigest()
    if requested_tag not in {None, "free_chat"} and not confirmed_switch:
        with db() as preflight:
            preflight.execute("BEGIN IMMEDIATE")
            owns_session(preflight, actor, session, create=True)
            existing = replay(preflight, scope, str(key), fingerprint)
            if existing:
                return existing
            allowed = True
            if request.attachment:
                candidate = source_row(preflight, session, request.attachment, metadata_only=True)
                allowed = bool(candidate and not candidate["removed"] and candidate["status"] not in {"failed", "cancelled"})
                if allowed and request.attachment_version:
                    allowed = bool(preflight.execute(
                        "SELECT 1 FROM resume_versions WHERE resume_id=? AND version=?",
                        (candidate["resume_id"], request.attachment_version),
                    ).fetchone())
        if allowed:
            try:
                route_score = score_route(requested_tag, text)
            except (ImportError, OSError, RuntimeError, ValueError):
                LOG.exception("workspace_router_unavailable")
                route_score = {"decision": "unavailable"}
        else:
            route_score = {"decision": "unavailable"}
    with (db() if transaction is None else nullcontext(transaction)) as conn:
        if transaction is None:
            conn.execute("BEGIN IMMEDIATE")
        owns_session(conn, actor, session, create=True)
        existing = replay(conn, scope, str(key), fingerprint)
        if existing:
            return existing
        source = source_row(conn, session, request.attachment, metadata_only=True) if request.attachment else None
        action = None
        version = request.attachment_version
        if version is None and source:
            version = source["active_version"] or 0
        invalid_version = bool(source and version and not conn.execute(
            "SELECT 1 FROM resume_versions WHERE resume_id=? AND version=?",
            (source["resume_id"], version),
        ).fetchone())
        if requested_tag and request.attachment and (not source or source["removed"] or source["status"] in {"failed", "cancelled"}):
            route, reason, reply = "clarify", "ATTACHMENT_UNAVAILABLE", "所选附件不可用，请重新选择。"
            action = None
        elif invalid_version:
            route, reason, reply = "clarify", "VERSION_UNAVAILABLE", "绑定的简历版本不可用，请重新选择。"
        elif route_score and route_score["decision"] in {"suggest_switch", "offer_free_chat"}:
            target = route_score["suggested_tag"]
            labels = {"free_chat": "自由对话", "resume_optimize": "简历优化",
                      "interview_prep": "面试准备", "job_search": "岗位筛选"}
            action = {"decision": route_score["decision"], "target_tag": target, "title": f"切换到{labels[target]}？"}
            route, reason, reply = "clarify", "TAG_MISMATCH", action["title"]
        elif route_score and route_score["decision"] in {"clarify", "unavailable"}:
            route, reason = "clarify", "WORKSPACE_INTENT_UNCLEAR"
            reply = ("目前无法检查这条消息是否适合当前模式。请稍后重试或切换到自由对话。"
                     if route_score["decision"] == "unavailable" else "这句话的目标还不明确，请补充你想完成的任务。")
            action = {"decision": "clarify", "title": "请明确本轮任务", "description": reply, "button_label": "补充需求"}
        elif requested_tag == "job_search":
            route, reason, reply = "job_search", "CONNECTOR_UNAVAILABLE", "岗位连接器尚未配置，本轮没有查询招聘平台。"
        elif requested_tag == "resume_optimize" and not request.attachment:
            route, reason, reply = "clarify", "ATTACHMENT_REQUIRED", "请在工作台选择本轮要优化的简历。"
        elif requested_tag in {"resume_optimize", "interview_prep"} and not request.attachment:
            route, reason, reply = "general_qa", None, None
        else:
            route, reason, reply, _ = respond(conn, session, request, allow_library=True, infer_route=requested_tag in {None, "free_chat"})
        if requested_tag:
            LOG.info("workspace_first_hop=%s session=%s", requested_tag, session)
        refs = {"attachment": request.attachment if source else None, "anchors": list(dict.fromkeys(request.anchors)),
                "version": version if source else None,
                "resume_id": source["resume_id"] if source and version else None}
        if requested_tag:
            refs["tag_id"] = requested_tag
            refs["conditions"] = conditions
            if route_score:
                refs["routing"] = route_score
        run, trace = uuid.uuid4().hex, uuid.uuid4().hex
        conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,0)", (run, session, trace, route, "queued", 1, "MESSAGE_ACCEPTED"))
        record_user_message(conn, actor, run, session, run, text, profile_sequence=True)
        history_reply = False
        preference_reply = conversation_reply(conn, actor, run, text) if requested_tag in {None, "free_chat"} else None
        if not preference_reply and requested_tag in {None,"free_chat"} and not request.attachment:
            from memory_engine import first_message_request
            if first_message_request(text):
                old=conn.execute("SELECT body FROM messages WHERE session_id=? AND role='user' AND id<>? ORDER BY sequence_no LIMIT 1",(session,run)).fetchone()
                history_reply = True
                preference_reply = "本会话最早一条消息是："+old[0] if old else "本会话还没有更早的消息。"
        if not preference_reply and reason in {None, "ATTACHMENT_NOT_READY"}:
            context = interview_context(conn, actor.id, text, refs["attachment"],
                                        source["generation"] if source else None, refs["version"])
            if context:
                refs.pop("history", None)
                refs["task_context"] = context
                conn.execute("UPDATE runs SET name='interview_plan' WHERE id=?", (run,))
        conn.execute("INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason) VALUES(?,1,'chat_input',?,'bound',0,'MESSAGE_ACCEPTED')",
                     (run, json.dumps(refs)))
        if source and not source["removed"]:
            conn.execute("INSERT INTO message_files(message_id,source_id,filename) VALUES(?,?,?)",
                         (run, request.attachment, source["name"]))
        row = get_run(conn, run)
        if preference_reply:
            result = finish(conn, row, "succeeded", "HISTORY_RETRIEVED" if history_reply else "PROFILE_UPDATED", preference_reply)
        elif reason == "ATTACHMENT_NOT_READY":
            result = transition(conn, row, "waiting_input", reason)
        elif reason is None or (version and reason in {"ANCHOR_UNAVAILABLE", "TEXT_UNAVAILABLE"}):
            result = transition(conn, row, "queued", "MESSAGE_ACCEPTED")
        else:
            status = ("succeeded" if reason == "PREVIEW_AVAILABLE" else
                      "failed" if reason in {"CONNECTOR_UNAVAILABLE", "KNOWLEDGE_UNAVAILABLE"} else "needs_input")
            result = finish(conn, row, status, reason, reply, **({"action": action} if action else {}), attachment=request.attachment if status == "succeeded" else None)
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, str(key), fingerprint, json.dumps(result)))
        return result


class Decision(BaseModel):
    action: Literal["switch", "dismiss"]


@router.post("/{session}/runs/{run}/decision")
def decide(session: str, run: str, body: Decision, actor: Actor = Depends(current_user)):
    from app import db, replay

    scope = "chat_decision:" + run
    fingerprint = body.action
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_session(conn, actor, session)
        row = get_run(conn, run, session)
        saved = replay(conn, scope, "decision", fingerprint)
        if saved is not None:
            return saved
        latest = conn.execute(
            "SELECT id,body FROM messages WHERE session_id=? AND role='user' ORDER BY sequence_no DESC LIMIT 1",
            (session,),
        ).fetchone()
        event = conn.execute(
            """SELECT json_extract(payload,'$.action') FROM events
               WHERE run_id=? AND json_extract(payload,'$.action') IS NOT NULL ORDER BY id DESC LIMIT 1""",
            (run,),
        ).fetchone()
        if row["status"] != "needs_input" or not latest or latest["id"] != run or not event:
            raise HTTPException(409, "WORKSPACE_ACTION_EXPIRED")
        if body.action == "switch":
            refs = json.loads(row["input_ref"])
            target = json.loads(event[0]).get("target_tag")
            if target not in CONDITION_KEYS:
                raise HTTPException(409, "WORKSPACE_ACTION_EXPIRED")
            request = Turn(text=latest["body"], tag_id=target, attachment=refs["attachment"],
                           attachment_version=refs["version"], anchors=refs["anchors"])
            result = {**accept(session, request, uuid.uuid4(), actor, transaction=conn, confirmed_switch=True), "tag_id": target}
        else:
            result = {"status": "dismissed"}
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, "decision", fingerprint, json.dumps(result)))
        return result


def evidence_for(conn, source, refs):
    version = refs["version"]
    anchors = refs["anchors"]
    if not version:
        blocks = json.loads(source["blocks"] or "[]")
        if anchors:
            by_anchor = {block["anchor"]: block for block in blocks}
            if any(anchor not in by_anchor for anchor in anchors):
                raise ModelServiceError("ANCHOR_UNAVAILABLE", "所选简历段落已不可用，请重新选择。")
            blocks = [by_anchor[anchor] for anchor in anchors]
        evidence = "\n".join(block["text"] for block in blocks)
    else:
        formal = conn.execute("SELECT body FROM resume_versions WHERE resume_id=? AND version=?",
                              (refs["resume_id"], version)).fetchone()
        if not formal or source["deleted"] or source["resume_id"] != refs["resume_id"]:
            raise ModelServiceError("VERSION_UNAVAILABLE", "绑定的简历版本不可用，请重新选择。")
        evidence = formal["body"]
        if anchors:
            snapshot = conn.execute("SELECT sections FROM rewrite_versions WHERE source_id=? AND version=?",
                                    (refs["attachment"], version)).fetchone()
            sections = json.loads(snapshot["sections"]) if snapshot else []
            target = set(anchors)
            selected = [s for s in sections if target.intersection(s["anchors"])]
            covered = {anchor for s in selected for anchor in s["anchors"]}
            if covered != target or any(s.get("rewrite_blocked") for s in selected):
                raise ModelServiceError("ANCHOR_UNAVAILABLE", "该版本无法精确对应所选范围，请重新选择。")
            evidence = "\n".join(s["text"] for s in selected)
    if not evidence.strip():
        raise ModelServiceError("TEXT_UNAVAILABLE", "这份简历可预览，正文暂不可读。")
    return evidence


def build_input(conn, row):
    refs = json.loads(row["input_ref"])
    text = conn.execute("SELECT body FROM messages WHERE id=?", (row["id"],)).fetchone()[0]
    context = refs.get("task_context")
    if context:
        text += "\n本次面试计划参数：" + json.dumps(context["parameters"], ensure_ascii=False)
    if refs["attachment"]:
        source = source_row(conn, row["session_id"], refs["attachment"])
        if not source or source["removed"] or source["status"] in {"failed", "cancelled"}:
            raise ModelServiceError("ATTACHMENT_UNAVAILABLE", "所选附件不可用，请重新选择。")
        if source["status"] != "ready":
            return None
        if context and source["generation"] != context["resources"]["resume"]["generation"]:
            raise ModelServiceError("ATTACHMENT_UNAVAILABLE", "附件版本已变化，请重新选择。")
        if row["name"] == "clarify":
            turn = Turn(text=text, attachment=refs["attachment"], anchors=refs["anchors"])
            _, reason, reply, _ = respond(conn, row["session_id"], turn, allow_library=True)
            if reason == "PREVIEW_AVAILABLE":
                finish(conn, row, "succeeded", reason, reply, attachment=refs["attachment"])
                return None
        return model_messages([], text, evidence_for(conn, source, refs))
    from context.orchestrator import conversation_context
    position = conn.execute("SELECT sequence_no FROM messages WHERE id=?",(row["id"],)).fetchone()[0]
    history,summary = conversation_context(conn,row["session_id"],position) if row["name"]=="general_qa" else ([],None)
    return model_messages(history, text, None, summary)


async def generate(row, messages):
    from app import db
    parts = []

    def on_delta(delta):
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not owns(conn, row):
                raise asyncio.CancelledError
            if not attachment_active(conn, row):
                raise ModelServiceError("ATTACHMENT_UNAVAILABLE", "所绑定的附件已失效。")
            publish(conn, row, "running", "MODEL_TOKEN", delta=delta)
        parts.append(delta)

    try:
        refs=json.loads(row["input_ref"])
        if row["name"]=="general_qa" and refs.get("tag_id") in {None,"free_chat"} and not refs.get("attachment"):
            from memory_engine import classify_preference,apply_operations
            from profiles import KEYS
            with db() as conn:
                current=conn.execute("SELECT m.body,s.owner_user_id FROM messages m JOIN sessions s ON s.id=m.session_id WHERE m.id=?",(row["id"],)).fetchone()
            if current and current["owner_user_id"]:
                try:
                    operations=await asyncio.to_thread(classify_preference,current["body"])
                    if operations:
                        with db() as conn:
                            conn.execute("BEGIN IMMEDIATE")
                            if not owns(conn,row) or not conn.execute("SELECT 1 FROM sessions s JOIN users u ON u.id=s.owner_user_id WHERE s.id=? AND s.owner_user_id=? AND u.status='active'",(row["session_id"],current["owner_user_id"])).fetchone():
                                return
                            results=apply_operations(conn,current["owner_user_id"],row["id"],operations)
                            reply="；".join(("已更新" if r["status"]=="applied" else "已有较新设置，未覆盖")+ "「"+KEYS[r["key"]]+"」" for r in results)
                            finish(conn,row,"succeeded","PROFILE_UPDATED",reply)
                        return
                except (ModelServiceError,ValueError,TypeError,KeyError,HTTPException):
                    LOG.warning("memory_extract_unavailable run_id=%s",row["id"])
        await stream_chat_completion(messages, on_delta, max_tokens=512, json_output=False)
        reply = "".join(parts)
        if not reply.strip():
            raise ModelServiceError("MODEL_RESPONSE_EMPTY", "模型没有返回有效正文。")
        status, reason = "succeeded", "MODEL_REPLIED"
    except ModelServiceError as error:
        status, reason, reply = "failed", error.code, error.safe_message
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if owns(conn, row):
            if not attachment_active(conn, row):
                finish(conn, row, "failed", "ATTACHMENT_UNAVAILABLE", "所绑定的附件已失效。")
            else:
                finish(conn, row, status, reason, reply)


def owns(conn, row):
    latest = get_run(conn, row["id"])
    return latest["status"] == "running" and latest["generation"] == row["generation"]


def attachment_active(conn, row):
    refs = json.loads(row["input_ref"])
    if not refs["attachment"]:
        return True
    source = source_row(conn, row["session_id"], refs["attachment"])
    return bool(source and not source["removed"] and source["status"] == "ready" and
                not (refs["version"] and (source["deleted"] or source["resume_id"] != refs["resume_id"])))


def recover(conn):
    # Retire unfinished old standalone commute runs without calling the provider.
    for row in conn.execute(QUERY + " WHERE r.name='commute_check' AND r.status IN ('queued','waiting_input','running','paused')").fetchall():
        finish(conn, row, "cancelled", "WORKSPACE_TAG_RETIRED", "独立通勤入口已停用，请使用岗位筛选中的通勤条件。")
    for row in conn.execute(QUERY + " WHERE r.status='running'").fetchall():
        transition(conn, row, "paused", "WORKER_RESTART")


async def supervise():
    from app import db
    tasks = {}
    maintenance = None
    pending_summary = set()
    try:
        while True:
            # SQLite transaction claims each attempt once and fences old writers.
            with db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                for run, (row, task) in list(tasks.items()):
                    if owns(conn, row) and not attachment_active(conn, row):
                        finish(conn, row, "failed", "ATTACHMENT_UNAVAILABLE", "所绑定的附件已失效。")
                    if not owns(conn, row) and not task.done():
                        task.cancel()
                    if task.done():
                        if not task.cancelled() and task.exception() and owns(conn, row):
                            finish(conn, row, "failed", "WORKER_ERROR", "本轮生成中断，请重新发送。")
                        if row["name"]=="general_qa" and get_run(conn,run)["status"]=="succeeded":
                            pending_summary.add(row["session_id"])
                        del tasks[run]
                for row in conn.execute(QUERY + " WHERE r.status IN ('queued','waiting_input') ORDER BY r.rowid").fetchall():
                    if len(tasks) >= 4:
                        break
                    if row["id"] in tasks:
                        continue
                    try:
                        messages = build_input(conn, row)
                    except ModelServiceError as error:
                        finish(conn, row, "failed", error.code, error.safe_message)
                        continue
                    if messages is None:
                        if row["status"] == "queued" and get_run(conn, row["id"])["status"] == "queued":
                            transition(conn, row, "waiting_input", "ATTACHMENT_NOT_READY")
                        continue
                    transition(conn, row, "running", "MODEL_REQUESTED")
                    tasks[row["id"]] = (row, asyncio.create_task(generate(row, messages)))
            if maintenance is not None and maintenance.done():
                if not maintenance.cancelled() and maintenance.exception():
                    LOG.warning("memory_summary_worker_failed")
                maintenance=None
            if maintenance is None and pending_summary:
                from memory.summary import maintain
                maintenance=asyncio.create_task(asyncio.to_thread(maintain,pending_summary.pop()))
            await asyncio.sleep(.12)
    finally:
        if maintenance is not None:
            maintenance.cancel()
            await asyncio.gather(maintenance,return_exceptions=True)
        for _, task in tasks.values():
            task.cancel()
        await asyncio.gather(*(task for _, task in tasks.values()), return_exceptions=True)


@router.post("/{session}/runs/{run}/commands")
def command(session: str, run: str, body: Command, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    from app import db, replay
    scope = "chat_run:" + run
    fingerprint = sha256(body.model_dump_json().encode()).hexdigest()
    key = str(idempotency_key)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_session(conn, actor, session)
        row = get_run(conn, run, session)
        existing = replay(conn, scope, key, fingerprint)
        if existing:
            return existing
        if body.generation != row["generation"]:
            raise HTTPException(409, "CHAT_GENERATION_CHANGED")
        if body.action == "stop" and row["status"] in ACTIVE:
            partial = "".join(event[0] for event in conn.execute(
                """SELECT json_extract(payload,'$.delta') FROM events WHERE run_id=?
                   AND json_extract(payload,'$.reason')='MODEL_TOKEN'
                   AND json_extract(payload,'$.generation')=? ORDER BY id""",
                (run, row["generation"]),
            ))
            result = finish(conn, row, "cancelled", "USER_STOPPED", partial or "已停止生成。")
        elif body.action == "pause" and row["status"] in {"running", "queued", "waiting_input"}:
            result = transition(conn, row, "paused", "USER_PAUSED")
        elif body.action == "resume" and row["status"] == "paused":
            conn.execute("UPDATE runs SET generation=generation+1 WHERE id=?", (run,))
            result = transition(conn, get_run(conn, run), "queued", "USER_RESUMED")
        else:
            raise HTTPException(409, "CHAT_STATE_CONFLICT")
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, key, fingerprint, json.dumps(result)))
        return result


@router.get("/{session}/runs/{run}/events")
def events(session: str, run: str, last_event_id: int = Header(default=0), actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        owns_session(conn, actor, session)
        get_run(conn, run, session)

    async def stream():
        cursor = max(0, last_event_id)
        heartbeat = 0.0
        while True:
            with db() as conn:
                conn.execute("BEGIN")
                if not session_actor(conn, actor.token_digest):
                    return
                row = get_run(conn, run, session)
                events = conn.execute("SELECT id,payload FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT 100",
                                      (run, cursor)).fetchall()
            for event in events:
                cursor = event["id"]
                yield f"id: {cursor}\ndata: {event['payload']}\n\n"
            if not events:
                if row["status"] not in ACTIVE:
                    return
                if time.monotonic() >= heartbeat:
                    yield ": heartbeat\n\n"
                    heartbeat = time.monotonic() + 10
                await asyncio.sleep(.12)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
