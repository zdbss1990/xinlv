from access import Actor, current_user, require_active
import re
import time
import uuid

from fastapi import Depends, APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/resumes")


class SaveResume(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    body: str = Field(min_length=1, max_length=150_000)
    version: int = Field(default=0, ge=0)


@router.get("")
def list_resumes(actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        rows = conn.execute("""
          SELECT r.id,v.title,v.body,v.version FROM resume_library r
          JOIN resume_versions v ON v.resume_id=r.id AND v.version=r.active_version
          WHERE r.deleted=0 AND r.owner_user_id=? ORDER BY v.created DESC
        """, (actor.id,))
        return [dict(row) for row in rows]


@router.put("/{resume_id}")
def save_resume(resume_id: str, body: SaveResume, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    from app import db, replay
    import hashlib
    import json

    title, content = body.title.strip(), body.body.strip()
    if not title or not content:
        raise HTTPException(422, "请填写简历名称和正文")
    scope = "resume.save:" + actor.id + ":" + resume_id
    fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        row = conn.execute("SELECT * FROM resume_library WHERE id=?", (resume_id,)).fetchone()
        if row and row["owner_user_id"] != actor.id:
            raise HTTPException(404, "RESOURCE_UNAVAILABLE")
        existing = replay(conn, scope, str(idempotency_key), fingerprint)
        if existing is not None:
            return existing
        if row and row["deleted"]:
            raise HTTPException(410, "该简历已删除")
        if (row["active_version"] if row else 0) != body.version:
            raise HTTPException(409, "简历版本已变化，请重新打开后保存")
        version = write_version(conn, resume_id, body.version, title, content, exists=row is not None, owner_user_id=actor.id)
        result = {"id": resume_id, "title": title, "body": content, "version": version}
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, str(idempotency_key), fingerprint, json.dumps(result)))
        return result


def write_version(conn, resume_id, base_version, title, content, *, exists, owner_user_id):
    version = base_version + 1
    if not exists:
        conn.execute("INSERT INTO resume_library(id,active_version,owner_user_id) VALUES(?,?,?)", (resume_id, version, owner_user_id))
    conn.execute("INSERT INTO resume_versions VALUES(?,?,?,?,?)", (resume_id, version, title, content, time.time()))
    conn.execute("DELETE FROM resume_search WHERE resume_id=?", (resume_id,))
    ordinal = 0
    for paragraph in re.finditer(r"\S[^\n]*(?:\n(?!\s*\n)[^\n]+)*", content):
        text = paragraph.group()
        for offset in range(0, len(text), 1200):
            chunk = text[offset:offset + 1200]
            conn.execute("INSERT INTO resume_chunks VALUES(?,?,?,?,?)",
                         (resume_id, version, ordinal, paragraph.start() + offset, chunk))
            conn.execute("INSERT INTO resume_search VALUES(?,?)", (resume_id, chunk))
            ordinal += 1
    conn.execute("UPDATE resume_library SET active_version=? WHERE id=?", (version, resume_id))
    return version


def mark_resume_deleted(conn, resume_id, version):
    updated = conn.execute("UPDATE resume_library SET deleted=1 WHERE id=? AND active_version=? AND deleted=0",
                           (resume_id, version)).rowcount
    if not updated:
        row = conn.execute("SELECT deleted FROM resume_library WHERE id=?", (resume_id,)).fetchone()
        if row and row["deleted"]:
            return
        raise HTTPException(409, "简历状态已变化")
    conn.execute("DELETE FROM resume_search WHERE resume_id=?", (resume_id,))


@router.delete("/{resume_id}")
def delete_resume(resume_id: str, version: int, actor: Actor = Depends(current_user)):
    from app import db
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        if not conn.execute("SELECT 1 FROM resume_library WHERE id=? AND owner_user_id=?", (resume_id, actor.id)).fetchone():
            raise HTTPException(404, "RESOURCE_UNAVAILABLE")
        mark_resume_deleted(conn, resume_id, version)
    return {"deleted": True}
