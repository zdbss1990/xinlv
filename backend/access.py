"""Account-scoped access checks shared by the private HTTP routes."""
import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

COOKIE = "xinglv_session"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf(token: str) -> str:
    return digest("xinglv-csrf:" + token)


def origin(request: Request) -> str:
    return os.getenv("XINGLV_PUBLIC_ORIGIN", str(request.base_url).rstrip("/")).rstrip("/")


def secure_cookie(request: Request) -> bool:
    return urlsplit(origin(request)).scheme == "https"


def cookie_name(request: Request) -> str:
    return "__Host-" + COOKIE if secure_cookie(request) else COOKIE


def check_origin(request: Request):
    if request.headers.get("origin") != origin(request) or request.headers.get("x-xinglv-request") != "1":
        raise HTTPException(403, "REQUEST_ORIGIN_INVALID")


@dataclass(frozen=True)
class Actor:
    id: str
    token_digest: str
    email: str


def session_actor(conn, token_digest):
    row = conn.execute("""
        SELECT u.id, COALESCE((SELECT email FROM user_identities WHERE user_id=u.id LIMIT 1),'') AS email
        FROM auth_sessions s JOIN users u ON u.id=s.user_id
        WHERE s.token_digest=? AND s.revoked_at IS NULL AND s.expires_at>?
          AND s.session_epoch=u.session_epoch AND u.status='active' AND u.reset_state='idle'
    """, (token_digest, int(time.time()))).fetchone()
    return Actor(row["id"], token_digest, row["email"]) if row else None


def current_user(request: Request) -> Actor:
    from app import db
    token = request.cookies.get(cookie_name(request))
    if not token or len(token) > 100:
        raise HTTPException(401, "AUTH_REQUIRED")
    with db() as conn:
        actor = session_actor(conn, digest(token))
    if not actor:
        raise HTTPException(401, "AUTH_REQUIRED")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
        if not hmac.compare_digest(request.headers.get("x-csrf-token", "").encode(), csrf(token).encode()):
            raise HTTPException(403, "CSRF_INVALID")
    return actor


def require_active(conn, actor):
    if session_actor(conn, actor.token_digest) != actor:
        raise HTTPException(401, "AUTH_REQUIRED")


def owns_session(conn, actor, session_id, *, create=False):
    if create:
        require_active(conn, actor)
        conn.execute("INSERT INTO sessions(id,created,owner_user_id) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                     (session_id, time.time(), actor.id))
    if not conn.execute("SELECT 1 FROM sessions WHERE id=? AND owner_user_id=?", (session_id, actor.id)).fetchone():
        raise HTTPException(404, "RESOURCE_UNAVAILABLE")


def owns_run(conn, actor, run_id):
    if not conn.execute("""SELECT 1 FROM runs r JOIN sessions s ON s.id=r.session_id
                           WHERE r.id=? AND s.owner_user_id=?""", (run_id, actor.id)).fetchone():
        raise HTTPException(404, "RESOURCE_UNAVAILABLE")


def record_user_message(conn, actor, message_id, session_id, run_id, body, *, profile_sequence=False):
    seq = None
    if profile_sequence:
        seq = conn.execute("UPDATE users SET profile_seq=profile_seq+1 WHERE id=? RETURNING profile_seq",
                           (actor.id,)).fetchone()[0]
    conn.execute("INSERT INTO messages(id,session_id,run_id,role,body,profile_intent_seq) VALUES(?,?,?,?,?,?)",
                 (message_id, session_id, run_id, "user", body, seq))
