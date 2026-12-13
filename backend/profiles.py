"""Typed profile fields, ordered writes and narrowly scoped context reads."""
import hashlib
import hmac
import json
import re
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, JsonValue

from access import Actor, current_user, require_active

router = APIRouter(prefix="/api")
KEYS = {
    "profile.display_name": "昵称", "career.primary_role": "主目标岗位",
    "career.alternate_roles": "备选岗位", "career.target_cities": "目标城市",
    "jobs.salary_min": "最低薪资", "jobs.commute_max_minutes": "通勤上限",
    "jobs.accept_remote": "接受远程", "interview.language": "面试默认语言",
    "interview.feedback_detail": "面试反馈详略", "resume.rewrite_style": "简历改写风格",
}
ENUMS = {"interview.language": {"zh-CN", "en"},
         "interview.feedback_detail": {"concise", "standard", "detailed"},
         "resume.rewrite_style": {"concise", "neutral", "detailed"}}
DEFAULTS = {"interview.language": "zh-CN", "interview.feedback_detail": "standard", "resume.rewrite_style": "neutral"}
LIST_LENGTHS = {"career.alternate_roles": 60, "career.target_cities": 40}
LANGUAGE_NAMES = {"中文": "zh-CN", "英语": "en", "英文": "en"}


class Change(BaseModel):
    operation: Literal["set", "append", "remove"] = "set"
    value: JsonValue
    expected_revision: int = Field(ge=0)


def check_key(key):
    if key not in KEYS:
        raise HTTPException(422, "UNKNOWN_FIELD")


def text_value(value, limit):
    if isinstance(value, str) and 0 < len(value.strip()) <= limit:
        return value.strip()
    raise HTTPException(422, "INVALID_PROFILE_VALUE")


def distinct(values):
    return list({value.casefold(): value for value in reversed(values)}.values())[::-1]


def normalize(key, value):
    if key in ENUMS and isinstance(value, str) and value in ENUMS[key]:
        return value
    if key in LIST_LENGTHS and isinstance(value, list) and 0 < len(value) <= 8:
        return distinct([text_value(entry, LIST_LENGTHS[key]) for entry in value])
    if key in {"career.primary_role", "profile.display_name"}:
        return text_value(value, 60 if key == "career.primary_role" else 40)
    if key == "jobs.accept_remote" and type(value) is bool:
        return value
    if key == "jobs.commute_max_minutes" and type(value) is int and 0 <= value <= 300:
        return value
    if (key == "jobs.salary_min" and isinstance(value, dict) and set(value) == {"amount_minor", "currency", "period"}
            and type(value["amount_minor"]) is int and 0 < value["amount_minor"] <= 1_000_000_000
            and value["currency"] in ("CNY", "TWD") and value["period"] in ("month", "year")):
        return value
    raise HTTPException(422, "INVALID_PROFILE_VALUE")


def read_fields(conn, user_id, keys):
    keys = list(dict.fromkeys(keys))
    for key in keys:
        check_key(key)
    fields = {}
    if keys:
        fields = {row["preference_key"]: row for row in conn.execute(
            "SELECT * FROM user_preferences WHERE user_id=? AND preference_key IN (SELECT value FROM json_each(?))",
            (user_id, json.dumps(keys)))}
    result = {}
    for key in keys:
        row = fields.get(key)
        from memory.cache import profile_cache
        value = profile_cache.get((user_id,key,row["revision"],row["value_json"]),lambda:json.loads(row["value_json"])) if row and row["value_json"] is not None else None
        result[key] = {"state": "set" if value is not None else "cleared" if row else "unset",
                       "value": value, "effective_value": value if value is not None else DEFAULTS.get(key),
                       "revision": row["revision"] if row else 0, "source": row["source"] if row else None}
    return result


def change_field(conn, user_id, key, operation, value, op_id, *, expected=None, message_id=None):
    check_key(key)
    if operation not in {"set", "append", "remove", "clear"} or operation in {"append", "remove"} and key not in LIST_LENGTHS:
        raise HTTPException(422, "INVALID_PROFILE_OPERATION")
    value = None if operation == "clear" else normalize(key, value)
    # The same SQLite transaction includes deduplication, ordering and field update.
    conn.execute("INSERT OR IGNORE INTO auth_settings(key,value) VALUES('profile_hmac',lower(hex(randomblob(32))))")
    secret = conn.execute("SELECT value FROM auth_settings WHERE key='profile_hmac'").fetchone()[0]
    input_digest = hmac.new(secret.encode(), json.dumps([key, operation, value, expected, message_id],
                           sort_keys=True, ensure_ascii=False).encode(), hashlib.sha256).hexdigest()
    previous = conn.execute("SELECT * FROM profile_mutations WHERE user_id=? AND operation_id=?", (user_id, op_id)).fetchone()
    if previous:
        if previous["request_digest"] != input_digest:
            raise HTTPException(409, "IDEMPOTENCY_CONFLICT")
        return {"status": previous["outcome"], "key": key, "revision": previous["resulting_revision"]}
    row = conn.execute("SELECT * FROM user_preferences WHERE user_id=? AND preference_key=?", (user_id, key)).fetchone()
    revision = row["revision"] if row else 0
    if expected is not None and revision != expected:
        raise HTTPException(409, {"code": "PROFILE_VERSION_CONFLICT", "revision": revision})
    if message_id:
        message = conn.execute("""SELECT m.profile_intent_seq FROM messages m JOIN sessions s ON s.id=m.session_id
             WHERE m.id=? AND m.role='user' AND s.owner_user_id=?""", (message_id, user_id)).fetchone()
        if not message or message[0] is None:
            raise HTTPException(404, "RESOURCE_UNAVAILABLE")
        seq = message[0]
    else:
        seq = conn.execute("UPDATE users SET profile_seq=profile_seq+1 WHERE id=? RETURNING profile_seq",
                           (user_id,)).fetchone()[0]
    outcome = "stale" if row and seq <= row["last_event_seq"] else "applied"
    now = int(time.time())
    # For collections replay ordered operations after the latest whole-field reset.
    # A delayed append can coexist with a later append, but not resurrect a reset value.
    from memory.snapshot import get_snapshot, maybe_snapshot
    snapshot = get_snapshot(conn,user_id,key) if key in LIST_LENGTHS else None
    floor = snapshot["through_seq"] if snapshot else 0
    if key in LIST_LENGTHS:
        reset = conn.execute("""SELECT MAX(event_seq) FROM memory_events
            WHERE user_id=? AND preference_key=? AND operation IN ('set','clear')""",(user_id,key)).fetchone()[0] or 0
        outcome = "stale" if seq <= max(reset,floor) or conn.execute(
            "SELECT 1 FROM memory_events WHERE user_id=? AND preference_key=? AND event_seq=?",(user_id,key,seq)).fetchone() else "applied"
    if outcome == "applied":
        conn.execute("INSERT INTO memory_events VALUES(?,?,?,?,?,?)",(user_id,key,seq,operation,json.dumps(value,ensure_ascii=False) if value is not None else None,message_id))
        latest_seq, latest_message = seq, message_id
        if key in LIST_LENGTHS:
            value = json.loads(snapshot["value_json"]) if snapshot and snapshot["value_json"] is not None else None
            events = conn.execute("""SELECT * FROM memory_events WHERE user_id=? AND preference_key=? AND event_seq>?
                 ORDER BY event_seq""",(user_id,key,floor))
            for event in events:
                v = json.loads(event["value_json"]) if event["value_json"] is not None else None
                op = event["operation"]
                if op in {"set","clear"}:
                    value = v
                elif op == "append":
                    value = normalize(key, distinct((value or [])+v))
                elif op == "remove":
                    value = [x for x in (value or []) if x.casefold() not in {y.casefold() for y in v}] or None
                latest_seq, latest_message = event["event_seq"], event["source_message_id"]
        revision += 1
        source = "conversation" if latest_message else "profile_form"
        conn.execute("""INSERT INTO user_preferences(user_id,preference_key,value_json,revision,last_event_seq,source,source_message_id,updated_at)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id,preference_key) DO UPDATE SET
            value_json=excluded.value_json,revision=excluded.revision,last_event_seq=excluded.last_event_seq,
            source=excluded.source,source_message_id=excluded.source_message_id,updated_at=excluded.updated_at""",
                     (user_id, key, json.dumps(value, ensure_ascii=False) if value is not None else None,
                      revision, latest_seq, source if value is not None else None, latest_message if value is not None else None, now))
        from memory.cache import profile_cache
        profile_cache.invalidate(lambda k:k[:2]==(user_id,key))
        if key in LIST_LENGTHS:
            maybe_snapshot(conn,user_id,key,latest_seq,value,latest_message,current_message=message_id)
    conn.execute("""INSERT INTO profile_mutations(user_id,operation_id,request_digest,preference_key,outcome,resulting_revision,created_at)
        VALUES(?,?,?,?,?,?,?)""", (user_id, op_id, input_digest, key, outcome, revision, now))
    return {"status": outcome, "key": key, "revision": revision}


def conversation_reply(conn, actor, message_id, text):
    """Explicit supported commands only. Incidental preferences stay in the conversation."""
    text = text.strip().rstrip("。！？!?.")
    if re.fullmatch(r"(?:你)?(?:记住|记得)了?我哪些偏好|查看我的(?:长期偏好|求职档案)", text):
        fields = read_fields(conn, actor.id, KEYS)
        items = [f"{KEYS[key]}：{json.dumps(field['value'], ensure_ascii=False)}"
                 for key, field in fields.items() if field["state"] == "set"]
        return "已记住：\n" + "\n".join(items) if items else "你还没有设置长期偏好。"
    key = None
    value = None
    operation = "set"
    language = re.fullmatch(r"以后(?:模拟)?面试(?:默认)?(?:用|使用)(中文|英文|英语)", text)
    role = re.fullmatch(r"(?:以后)?(?:主要投|主目标改成)([^。！？!?,，]+)", text)
    extra = re.fullmatch(r"(?:以后)?也考虑([^。！？!?,，]+)", text)
    commute = re.fullmatch(r"以后通勤上限(?:设为|改成)?\s*(\d{1,3})\s*分钟", text)
    remote = re.fullmatch(r"以后(不接受|接受)远程(?:岗位)?", text)
    forget = re.fullmatch(r"(?:清除|忘掉|恢复默认)(?:我的|我之前的)?(.+)", text)
    if language:
        key, value = "interview.language", LANGUAGE_NAMES[language[1]]
    elif role:
        key, value = "career.primary_role", role[1]
    elif extra:
        key, value, operation = "career.alternate_roles", [extra[1]], "append"
    elif commute:
        key, value = "jobs.commute_max_minutes", int(commute[1])
    elif remote:
        key, value = "jobs.accept_remote", remote[1] == "接受"
    elif forget:
        key = {**{label: field for field, label in KEYS.items()}, "通勤要求": "jobs.commute_max_minutes",
               "面试语言": "interview.language"}.get(forget[1])
        operation = "clear"
    if key is None:
        return None
    try:
        result = change_field(conn, actor.id, key, operation, value, f"chat:{message_id}:{key}", message_id=message_id)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        return f"暂未保存「{KEYS[key]}」，请检查设置范围。"
    if result["status"] == "stale":
        return f"「{KEYS[key]}」已有更新，本次未覆盖。"
    return f"已清除「{KEYS[key]}」。" if operation == "clear" else f"已保存「{KEYS[key]}」。"


def interview_context(conn, user_id, text, attachment, generation, version):
    if not re.search(r"面试计划|面试.{0,8}准备计划|准备.{0,5}面试计划", text):
        return None
    time_match = re.search(r"(\d{1,2})\s*天", text)
    language = re.search(r"(?:这次|本次)?\s*(?:请)?(?:用|使用)(中文|英文|英语)", text)
    keys = ["career.primary_role"]
    if not language:
        keys.append("interview.language")
    values = read_fields(conn, user_id, keys)
    return {"task": "interview_plan", "resources": {"resume": {"id": attachment, "generation": generation,
              "version": version} if attachment else None, "job_description": None},
            "parameters": {"days": int(time_match[1]) if time_match else 7,
                           "language": LANGUAGE_NAMES[language[1]] if language else values["interview.language"]["effective_value"],
                           "target_role": values["career.primary_role"]["effective_value"]}}


@router.post("/sessions", status_code=201)
def create_session(actor: Actor = Depends(current_user), idempotency_key: uuid.UUID = Header()):
    from app import db, replay
    from access import owns_session
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        scope = "session.create:" + actor.id
        existing = replay(conn, scope, str(idempotency_key), "create")
        if existing:
            return existing
        session = uuid.uuid4().hex
        owns_session(conn, actor, session, create=True)
        result = {"session_id": session}
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, str(idempotency_key), "create", json.dumps(result)))
        return result


@router.get("/me/profile-card")
def profile(keys: list[str] | None = Query(default=None), actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        return {"fields": read_fields(conn, actor.id, list(KEYS) if keys is None else keys)}


@router.put("/me/profile-card/fields/{key}")
def put_field(key: str, body: Change, actor: Actor = Depends(current_user), idempotency_key: uuid.UUID = Header()):
    from app import db
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        return change_field(conn, actor.id, key, body.operation, body.value, str(idempotency_key),
                            expected=body.expected_revision)


@router.delete("/me/profile-card/fields/{key}")
def delete_field(key: str, expected_revision: int = Query(ge=0), actor: Actor = Depends(current_user),
                 idempotency_key: uuid.UUID = Header()):
    from app import db
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        return change_field(conn, actor.id, key, "clear", None, str(idempotency_key), expected=expected_revision)
