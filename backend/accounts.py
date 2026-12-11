"""Local username/password accounts and revocable web sessions."""
import hashlib
import hmac
import os
import re
import secrets
import time
import uuid
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from access import Actor, check_origin, cookie_name, csrf, current_user, digest, secure_cookie, session_actor

router = APIRouter(prefix="/api/auth")
SESSION_SECONDS = 7 * 86400
USERNAME = re.compile(r"[a-zA-Z0-9_-]{3,32}")
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
PASSWORD_SLOTS = BoundedSemaphore(4)
UNKNOWN_PASSWORD_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))


class Credentials(BaseModel):
    username: Annotated[str, Field(max_length=64)]
    password: Annotated[str, Field(min_length=1, max_length=256)]

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value):
        value = value.strip()
        if not USERNAME.fullmatch(value):
            raise ValueError("用户名须为 3–32 位字母、数字、下划线或连字符。")
        return value.lower()


class Registration(Credentials):
    password: Annotated[str, Field(min_length=8, max_length=256)]


@contextmanager
def password_slot():
    if not PASSWORD_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "RATE_LIMITED", headers={"Retry-After": "1"})
    try:
        yield
    finally:
        PASSWORD_SLOTS.release()


def rate_limit(request, action, username):
    from app import db
    secret = os.getenv("XINGLV_AUTH_RATE_SECRET")
    now = int(time.time())
    window = now // 60 * 60
    host = request.client.host if request.client else "unknown"
    buckets = [("ip:" + host, 25), ("username:" + username, 6)]
    blocked = False
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not secret:
            conn.execute("INSERT OR IGNORE INTO auth_settings(key,value) VALUES('rate_secret',?)", (secrets.token_hex(32),))
            secret = conn.execute("SELECT value FROM auth_settings WHERE key='rate_secret'").fetchone()[0]
        for subject, limit in buckets:
            hashed = hmac.new(secret.encode(), subject.encode(), hashlib.sha256).hexdigest()
            count = conn.execute("""INSERT INTO auth_request_limits(action,subject_digest,window_start) VALUES(?,?,?)
                ON CONFLICT(action,subject_digest,window_start) DO UPDATE SET attempt_count=attempt_count+1
                RETURNING attempt_count""", (action, hashed, window)).fetchone()[0]
            blocked |= count > limit
        conn.execute("DELETE FROM auth_request_limits WHERE window_start < ?", (now - 3600,))
    if blocked:
        raise HTTPException(429, "RATE_LIMITED", headers={"Retry-After": str(window + 60 - now)})


def issue_session(conn, user_id, epoch):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    conn.execute("""INSERT INTO auth_sessions(token_digest,user_id,session_epoch,created_at,expires_at)
        VALUES(?,?,?,?,?)""", (digest(token), user_id, epoch, now, now + SESSION_SECONDS))
    return token


def session_response(request, response, user_id, username, token):
    response.set_cookie(cookie_name(request), token, max_age=SESSION_SECONDS, httponly=True,
                        samesite="lax", secure=secure_cookie(request), path="/")
    return {"user": {"id": user_id, "username": username}, "csrf_token": csrf(token)}


@router.post("/register", status_code=201)
def register(body: Registration, request: Request, response: Response):
    from app import db
    check_origin(request)
    rate_limit(request, "register", body.username)
    with db() as conn:
        if conn.execute("SELECT 1 FROM local_credentials WHERE username=?", (body.username,)).fetchone():
            raise HTTPException(409, "USERNAME_TAKEN")
    with password_slot():
        password_hash = PASSWORDS.hash(body.password)
    user_id = uuid.uuid4().hex
    now = int(time.time())
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO users(id,created_at) VALUES(?,?)", (user_id, now))
        inserted = conn.execute("""INSERT INTO local_credentials(user_id,username,password_hash,created_at)
            VALUES(?,?,?,?) ON CONFLICT(username) DO NOTHING""", (user_id, body.username, password_hash, now))
        if not inserted.rowcount:
            # The exception also rolls back the preceding user insert.
            raise HTTPException(409, "USERNAME_TAKEN")
        token = issue_session(conn, user_id, 0)
    return session_response(request, response, user_id, body.username, token)


def credential(conn, username):
    return conn.execute("""
        SELECT c.user_id,c.password_hash,u.session_epoch
        FROM local_credentials c JOIN users u ON u.id=c.user_id
        WHERE c.username=? AND u.status='active'
    """, (username,)).fetchone()


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    from app import db
    check_origin(request)
    rate_limit(request, "login", body.username)
    with db() as conn:
        account = credential(conn, body.username)
    with password_slot():
        try:
            PASSWORDS.verify(account["password_hash"] if account else UNKNOWN_PASSWORD_HASH, body.password)
        except VerificationError:
            raise HTTPException(401, "INVALID_CREDENTIALS") from None
    if not account:
        raise HTTPException(401, "INVALID_CREDENTIALS")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = credential(conn, body.username)
        if current != account:
            raise HTTPException(401, "INVALID_CREDENTIALS")
        token = issue_session(conn, account["user_id"], account["session_epoch"])
    return session_response(request, response, account["user_id"], body.username, token)


@router.get("/me")
def me(request: Request, actor: Actor = Depends(current_user)):
    return {"user": {"id": actor.id, "username": actor.username}, "csrf_token": csrf(request.cookies[cookie_name(request)])}


@router.post("/logout", status_code=204)
def logout(request: Request):
    from app import db
    check_origin(request)
    token = request.cookies.get(cookie_name(request))
    if token and len(token) <= 100:
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            marker = digest(token)
            if session_actor(conn, marker):
                if not hmac.compare_digest(request.headers.get("x-csrf-token", "").encode(), csrf(token).encode()):
                    raise HTTPException(403, "CSRF_INVALID")
                conn.execute("UPDATE auth_sessions SET revoked_at=? WHERE token_digest=?",
                             (int(time.time()), marker))
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(request), path="/", secure=secure_cookie(request), httponly=True, samesite="lax")
    return response
