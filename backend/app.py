from access import Actor, current_user, owns_session, owns_run, require_active, session_actor
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

import fitz
from pdf_blocks import extract_pdf_blocks
from documents import convert_docx, docx_paragraphs
from resumes import router as resume_router
from chat import router as chat_router
from chat_runtime import recover as recover_chat, router as chat_runtime_router, supervise as supervise_chat
from rewrite import router as rewrite_router, execute as execute_rewrite
from models import router as models_router
from map_places import router as map_router
from fastapi import Depends, BackgroundTasks, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from accounts import router as account_router
from profiles import router as profile_router
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

LOG = logging.getLogger("uvicorn.error")
DATABASE = os.getenv("XINGLV_DB", "xinglv.sqlite3")
MAX_BYTES = 15 * 1024 * 1024
PDF_LOCK = threading.Lock()


@contextmanager
def db():
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def snapshot(conn, run_id):
    row = conn.execute(
        """SELECT r.*,a.pages,a.text_pages,a.format,a.preview IS NOT NULL AS has_pdf FROM runs r
           JOIN artifacts a ON a.run_id=r.id WHERE r.id=?""", (run_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "找不到上传任务")
    state = dict(row)
    if state["status"] in ("running", "paused"):
        progress = conn.execute("SELECT MAX(page), MAX(total) FROM upload_page_checkpoints WHERE run_id=?", (run_id,)).fetchone()
        if progress[0] is not None:
            state["progress"] = {"stage": "parse_pages", "completed": progress[0], "total": progress[1]}
    return state


def publish(conn, run_id):
    state = snapshot(conn, run_id)
    conn.execute("INSERT INTO events(run_id,payload) VALUES(?,?)", (run_id, json.dumps(state)))
    return state


def report_upload_progress(run_id, generation, stage, completed=None, total=None):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = snapshot(conn, run_id)
        if state["generation"] != generation or state["status"] != "running" or state["removed"]:
            return False
        state["progress"] = {"stage": stage, "completed": completed, "total": total}
        conn.execute("INSERT INTO events(run_id,payload) VALUES(?,?)", (run_id, json.dumps(state)))
        return True


def save_pdf_page(run_id, generation, page, total, blocks):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = snapshot(conn, run_id)
        if state["generation"] != generation or state["status"] != "running" or state["removed"]:
            return False
        conn.execute("INSERT INTO upload_page_checkpoints VALUES(?,?,?,?,?)",
                     (run_id, page, total, json.dumps(blocks), int(bool(blocks))))
        publish(conn, run_id)
        return True


def process(run_id, generation):
    with db() as conn:
        row = conn.execute(
            """SELECT r.*, a.original, a.format FROM runs r JOIN artifacts a ON a.run_id=r.id
               WHERE r.id=? AND r.generation=? AND r.status='running'""", (run_id, generation)
        ).fetchone()
    if row is None:
        return
    started = time.monotonic()
    preview = None
    pages = text_pages = 0
    blocks = []
    status, reason = "ready", "PREVIEW_READY"
    source = row["original"]
    file_format = row["format"]
    try:
        if file_format == "docx":
            report_upload_progress(run_id, generation, "extract_text")
            paragraphs = docx_paragraphs(source)
            blocks = [{"anchor": f"paragraph:{index}", "text": value}
                      for index, value in enumerate(paragraphs, 1) if value.strip()]
            report_upload_progress(run_id, generation, "convert_preview")
            source = convert_docx(source)
            if source is None:
                status, reason = ("ready", "DOCX_TEXT_FALLBACK") if blocks else ("failed", "DOCX_CONVERSION_FAILED")
        elif file_format in {"txt", "md"}:
            lines = source.decode("utf-8-sig").splitlines()
            blocks = [{"anchor": f"line:{index}", "text": value}
                      for index, value in enumerate(lines, 1) if value.strip()]
            if not blocks:
                status, reason = "failed", "IDENTIFIED_EMPTY_TEXT"
        if source and file_format in {"docx", "pdf"}:
            with PDF_LOCK, fitz.open(stream=source, filetype="pdf") as document:
                if document.needs_pass or not 0 < document.page_count <= 200:
                    raise ValueError("Unsupported page count or encryption")
                pages = document.page_count
                # PDF input is immutable. Resume from durable, atomically committed page results.
                completed = 0
                with db() as conn:
                    current = snapshot(conn, run_id)
                proceed = current["generation"] == generation and current["status"] == "running" and not current["removed"]
                if file_format == "pdf":
                    with db() as conn:
                        saved = conn.execute("SELECT * FROM upload_page_checkpoints WHERE run_id=? ORDER BY page", (run_id,)).fetchall()
                    if saved:
                        completed = saved[-1]["page"]
                        if saved[-1]["total"] != pages:
                            raise ValueError("PDF page count changed")
                        for entry in saved:
                            blocks.extend(json.loads(entry["blocks"]))
                            text_pages += entry["has_text"]
                    else:
                        proceed = proceed and save_pdf_page(run_id, generation, 0, pages, [])
                else:
                    proceed = proceed and report_upload_progress(run_id, generation, "parse_pages", 0, pages)
                for page_number in range(completed + 1, pages + 1):
                    if not proceed:
                        break
                    with db() as conn:
                        current = snapshot(conn, run_id)
                    if current["generation"] != generation or current["status"] != "running" or current["removed"]:
                        proceed = False
                        break
                    page = document[page_number - 1]
                    page.get_pixmap(matrix=fitz.Matrix(.25, .25))
                    extracted = extract_pdf_blocks(page, page_number)
                    if file_format == "pdf":
                        proceed = save_pdf_page(run_id, generation, page_number, pages, extracted)
                        if proceed:
                            blocks.extend(extracted)
                    else:
                        proceed = report_upload_progress(run_id, generation, "parse_pages", page_number, pages)
                    if proceed:
                        text_pages += bool(extracted)
                if proceed:
                    preview = document.tobytes(garbage=3)
                if document.is_repaired:
                    reason = "PDF_REPAIRED_VERIFY_PAGES"
                elif text_pages != pages:
                    reason = "TEXT_UNAVAILABLE_ON_SOME_PAGES"
    except (RuntimeError, ValueError):
        if file_format == "docx" and blocks:
            status, reason = "ready", "DOCX_TEXT_FALLBACK"
        else:
            status, reason = "failed", "DOCUMENT_UNREADABLE"
    elapsed = int((time.monotonic() - started) * 1000)
    with db() as conn:
        changed = conn.execute(
            """UPDATE runs SET status=?,reason=? WHERE id=? AND generation=?
               AND status='running' AND removed=0""", (status, reason, run_id, generation)
        ).rowcount
        result = reason if changed else "STALE_GENERATION"
        conn.execute(
            """INSERT INTO nodes(run_id,generation,name,input_ref,status,elapsed_ms,reason)
               VALUES(?,?,?,?,?,?,?)""", (run_id, generation, "render_pdf", "upload:" + run_id,
                                            status if changed else "discarded", elapsed, result)
        )
        if changed:
            conn.execute("DELETE FROM upload_page_checkpoints WHERE run_id=?", (run_id,))
            conn.execute("UPDATE artifacts SET preview=?,pages=?,text_pages=?,blocks=? WHERE run_id=?",
                         (preview if status == "ready" else None, pages, text_pages, json.dumps(blocks), run_id))
            conn.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)", (run_id, generation, status))
            publish(conn, run_id)
    LOG.info("trace_id=%s run_id=%s generation=%s node=render_pdf elapsed_ms=%s reason=%s",
             row["trace_id"], run_id, generation, elapsed, result)


@asynccontextmanager
async def lifespan(_app):
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(Path(__file__).with_name("001.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
            conn.executescript(Path(__file__).with_name("002.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
            conn.executescript(Path(__file__).with_name("003.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 4:
            conn.executescript(Path(__file__).with_name("004.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 5:
            conn.executescript(Path(__file__).with_name("005.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 6:
            conn.executescript(Path(__file__).with_name("006.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 7:
            conn.executescript(Path(__file__).with_name("007.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 8:
            conn.executescript(Path(__file__).with_name("008.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 9:
            conn.executescript(Path(__file__).with_name("009.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 10:
            conn.executescript(Path(__file__).with_name("010.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 11:
            conn.executescript(Path(__file__).with_name("011.sql").read_text())
        if conn.execute("PRAGMA user_version").fetchone()[0] < 12:
            conn.executescript(Path(__file__).with_name("012.sql").read_text())
        queued_rewrites = [row[0] for row in conn.execute(
            "SELECT r.id FROM runs r JOIN sessions s ON s.id=r.session_id WHERE s.owner_user_id IS NOT NULL AND r.name='resume_section_rewrite' AND r.status='queued'")]
        interrupted = conn.execute("SELECT id FROM runs WHERE status='running' AND id IN (SELECT run_id FROM artifacts)").fetchall()
        for row in interrupted:
            conn.execute("UPDATE runs SET status='paused',generation=generation+1,reason='WORKER_RESTART' WHERE id=?", (row["id"],))
            publish(conn, row["id"])
        recover_chat(conn)
        for row in conn.execute("SELECT r.id,r.session_id,r.trace_id,r.generation FROM runs r JOIN sessions s ON s.id=r.session_id WHERE s.owner_user_id IS NOT NULL AND r.status='running' AND r.id NOT IN (SELECT run_id FROM artifacts)").fetchall():
            result = {"run_id": row["id"], "trace_id": row["trace_id"], "status": "failed", "reason": "WORKER_RESTART", "generation": row["generation"]}
            conn.execute("UPDATE runs SET status='failed',reason='WORKER_RESTART' WHERE id=?", (row["id"],))
            conn.execute("INSERT INTO messages(id,session_id,run_id,role,body) VALUES(?,?,?,?,?)", (uuid.uuid4().hex, row["session_id"], row["id"],
                                                                    "assistant", "服务已重启，本轮任务中断。请重新发送。"))
            conn.execute("""INSERT INTO checkpoints(run_id,generation,node) VALUES(?,?,'failed')
                          ON CONFLICT(run_id,generation) DO UPDATE SET node=excluded.node""",
                         (row["id"],row["generation"]))
            conn.execute("INSERT INTO events(run_id,payload) VALUES(?,?)", (row["id"], json.dumps(result)))
            conn.execute("UPDATE commands SET response=? WHERE scope=? AND json_extract(response,'$.run_id')=?",
                         (json.dumps(result), "chat:" + row["session_id"], row["id"]))
    recovery = [asyncio.create_task(asyncio.to_thread(execute_rewrite, run)) for run in queued_rewrites]
    chat_worker = asyncio.create_task(supervise_chat())
    try:
        yield
    finally:
        chat_worker.cancel()
        await asyncio.gather(chat_worker, *recovery, return_exceptions=True)


app = FastAPI(lifespan=lifespan)
app.include_router(account_router)
app.include_router(profile_router)
if os.getenv("XINGLV_ENV") in {"development", "test"} and os.getenv("XINGLV_ACCEPTANCE") == "1":
    from acceptance_api import router as acceptance_router
    app.include_router(acceptance_router)
app.include_router(resume_router)
app.include_router(chat_router)
app.include_router(chat_runtime_router)
app.include_router(rewrite_router)
app.include_router(models_router)
app.include_router(map_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=os.getenv("XINGLV_ALLOWED_HOSTS", "127.0.0.1,localhost,testserver").split(","))


def replay(conn, scope, key, fingerprint):
    existing = conn.execute("SELECT fingerprint,response FROM commands WHERE scope=? AND key=?", (scope, key)).fetchone()
    if existing:
        if fingerprint != existing["fingerprint"]:
            raise HTTPException(409, "幂等键已用于其他请求")
        return json.loads(existing["response"])


@app.post("/api/uploads")
def upload(background: BackgroundTasks, session_id: str, file: UploadFile = File(...),
           idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "PDF 最大 15 MB")
    filename = (file.filename or "resume.pdf")[:180]
    file_format = Path(filename).suffix.lower().lstrip(".")
    if file_format == "pdf" and data.startswith(b"%PDF-"):
        pass
    elif file_format == "docx" and data.startswith(b"PK"):
        pass
    elif file_format in {"txt", "md"} and b"\0" not in data:
        try:
            data.decode("utf-8-sig")
        except UnicodeError as error:
            raise HTTPException(415, "请选择 UTF-8 文本文件") from error
    else:
        raise HTTPException(415, "请选择 PDF、DOCX、TXT 或 Markdown 简历")
    digest = hashlib.sha256(filename.encode() + b"\0" + data).hexdigest()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        owns_session(conn, actor, session_id, create=True)
        scope = "upload:" + session_id
        key = str(idempotency_key)
        existing = replay(conn, scope, key, digest)
        if existing:
            return existing
        run_id, trace_id = uuid.uuid4().hex, uuid.uuid4().hex
        conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,0)",
                     (run_id, session_id, trace_id, filename, "running", 1, "UPLOAD_ACCEPTED"))
        conn.execute("INSERT INTO artifacts(run_id,original,format) VALUES(?,?,?)", (run_id, data, file_format))
        conn.execute("INSERT INTO audit(run_id,action,at) VALUES(?,?,?)", (run_id, "upload", time.time()))
        result = publish(conn, run_id)
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (scope, key, digest, json.dumps(result)))
    background.add_task(process, run_id, 1)
    return result


@app.get("/api/sessions/{session_id}/uploads")
def uploads(session_id: str, actor: Actor = Depends(current_user)):
    with db() as conn:
        owns_session(conn, actor, session_id)
        return [snapshot(conn, row["id"]) for row in conn.execute(
            "SELECT id FROM runs WHERE session_id=? AND removed=0 AND id IN (SELECT run_id FROM artifacts) ORDER BY rowid DESC", (session_id,))]


@app.get("/api/uploads")
def upload_history(session_id: list[str] = Query(), actor: Actor = Depends(current_user)):
    with db() as conn:
        return [dict(row) for row in conn.execute("""
            SELECT r.id, r.session_id, r.name, r.status, a.format,
                   a.preview IS NOT NULL AS has_pdf, u.at AS uploaded_at,
                   COALESCE(l.active_version, 0) AS version
            FROM runs r JOIN artifacts a ON a.run_id=r.id
            JOIN audit u ON u.run_id=r.id AND u.action='upload'
            JOIN sessions s ON s.id=r.session_id AND s.owner_user_id=?
            LEFT JOIN rewrite_documents d ON d.source_id=r.id
            LEFT JOIN resume_library l ON l.id=d.resume_id
            WHERE r.removed=0 AND COALESCE(l.deleted, 0)=0
              AND r.session_id IN (SELECT value FROM json_each(?))
            ORDER BY u.at DESC, r.id
        """, (actor.id, json.dumps(session_id)))]


@app.get("/api/uploads/{run_id}")
def get_upload(run_id: str, actor: Actor = Depends(current_user)):
    with db() as conn:
        owns_run(conn, actor, run_id)
        return snapshot(conn, run_id)


@app.get("/api/uploads/{run_id}/pdf")
def pdf(run_id: str, actor: Actor = Depends(current_user)):
    with db() as conn:
        owns_run(conn, actor, run_id)
        row = conn.execute("""SELECT CASE WHEN format='pdf' AND reason!='PDF_REPAIRED_VERIFY_PAGES'
                                     THEN original ELSE preview END AS preview
                              FROM artifacts JOIN runs ON id=run_id
                              WHERE id=? AND status='ready' AND removed=0""", (run_id,)).fetchone()
        if row is None or row["preview"] is None:
            raise HTTPException(404, "预览不可用")
        return Response(row["preview"], media_type="application/pdf", headers={"Cache-Control": "no-store"})


@app.get("/api/uploads/{run_id}/draft")
def draft(run_id: str, actor: Actor = Depends(current_user)):
    with db() as conn:
        owns_run(conn, actor, run_id)
        row = conn.execute("""SELECT blocks FROM artifacts JOIN runs ON id=run_id
                              WHERE id=? AND status='ready' AND removed=0""", (run_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "预填草稿不可用")
        return {"source_id": run_id, "blocks": json.loads(row["blocks"] or "[]")}


class Command(BaseModel):
    action: Literal["pause", "resume", "stop", "remove"]
    expected_version: int | None = None


@app.post("/api/uploads/{run_id}/commands")
def command(run_id: str, body: Command, background: BackgroundTasks, idempotency_key: uuid.UUID = Header(), actor: Actor = Depends(current_user)):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_active(conn, actor)
        owns_run(conn, actor, run_id)
        key = str(idempotency_key)
        fingerprint = body.action if body.expected_version is None else body.model_dump_json()
        existing = replay(conn, run_id, key, fingerprint)
        if existing:
            return existing
        old = snapshot(conn, run_id)
        action = body.action
        states = {"pause": ("running",), "resume": ("paused",), "stop": ("running", "paused"),
                  "remove": ("running", "paused", "failed", "ready", "cancelled")}
        if old["removed"] or old["status"] not in states[action]:
            raise HTTPException(409, "当前状态不支持此操作")
        if action == "remove" and body.expected_version is not None:
            linked = conn.execute("""
                SELECT l.id, l.active_version, l.deleted, l.owner_user_id FROM rewrite_documents d
                JOIN resume_library l ON l.id=d.resume_id WHERE d.source_id=?
            """, (run_id,)).fetchone()
            if linked and linked["owner_user_id"] != actor.id:
                raise HTTPException(404, "RESOURCE_UNAVAILABLE")
            if (linked["active_version"] if linked else 0) != body.expected_version or (linked and linked["deleted"]):
                raise HTTPException(409, "简历版本已变化，请刷新后再删除")
            if linked:
                from resumes import mark_resume_deleted
                mark_resume_deleted(conn, linked["id"], body.expected_version)
        status = {"pause": "paused", "resume": "running", "stop": "cancelled", "remove": "cancelled"}[action]
        generation = old["generation"] + 1
        conn.execute("UPDATE runs SET status=?,generation=?,reason=?,removed=? WHERE id=?",
                     (status, generation, action.upper(), action == "remove", run_id))
        if action in {"stop", "remove"}:
            conn.execute("DELETE FROM upload_page_checkpoints WHERE run_id=?", (run_id,))
            conn.execute("UPDATE artifacts SET original=NULL,preview=NULL,blocks=NULL WHERE run_id=?", (run_id,))
        conn.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?,?)", (run_id, generation, status))
        conn.execute("INSERT INTO audit(run_id,action,at) VALUES(?,?,?)", (run_id, action, time.time()))
        result = publish(conn, run_id)
        conn.execute("INSERT INTO commands VALUES(?,?,?,?)", (run_id, key, fingerprint, json.dumps(result)))
    if action == "resume":
        background.add_task(process, run_id, generation)
    return result


@app.exception_handler(RequestValidationError)
async def safe_validation_errors(_request, error):
    return JSONResponse({"detail": "INVALID_INPUT", "fields": [
        {"field": ".".join(str(part) for part in item["loc"]), "message": item["msg"]}
        for item in error.errors()
    ]}, status_code=422)


@app.middleware("http")
async def request_observability(request: Request, call_next):
    trace_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        LOG.exception(json.dumps({
            "level": "ERROR",
            "event": "http.unhandled_exception",
            "trace_id": trace_id,
            "method": request.method,
            "path": request.url.path,
            "elapsed_ms": elapsed_ms,
        }, ensure_ascii=False))
        response = JSONResponse(
            status_code=500,
            content={"detail": "INTERNAL_SERVER_ERROR", "trace_id": trace_id},
        )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = trace_id
    elapsed_ms = int((time.monotonic() - started) * 1000)
    level = logging.ERROR if response.status_code >= 500 else logging.WARNING if response.status_code >= 400 else logging.INFO
    LOG.log(level, json.dumps({
        "level": logging.getLevelName(level),
        "event": "http.request",
        "trace_id": trace_id,
        "method": request.method,
        "path": request.url.path,
        "status_code": response.status_code,
        "elapsed_ms": elapsed_ms,
    }, ensure_ascii=False))
    return response


@app.get("/api/uploads/{run_id}/events")
def events(run_id: str, last_event_id: int = Header(default=0), actor: Actor = Depends(current_user)):
    with db() as conn:
        owns_run(conn, actor, run_id)
        snapshot(conn, run_id)

    async def stream():
        cursor = last_event_id
        while True:
            with db() as conn:
                if not session_actor(conn, actor.token_digest):
                    return
                rows = conn.execute("SELECT id,payload FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT 100",
                                    (run_id, cursor)).fetchall()
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\ndata: {row['payload']}\n\n"
            if not rows:
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
