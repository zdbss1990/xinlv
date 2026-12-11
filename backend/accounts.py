"""Web sessions and the server-side email/password identity adapter."""
import hashlib
import hmac
import os
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from access import Actor, check_origin, cookie_name, csrf, current_user, digest, secure_cookie, session_actor

router = APIRouter(prefix="/api/auth")
SESSION_SECONDS = 7 * 86400
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


@dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    email: str
    grant: str = field(default="", repr=False)


class ProviderError(Exception):
    def __init__(self, code, status=503):
        self.code, self.status = code, status
        super().__init__(code)


class SupabaseIdentity:
    name = "supabase"

    def __init__(self, url, key):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise HTTPException(503, "IDENTITY_NOT_CONFIGURED")
        self.url, self.key = url.rstrip("/") + "/auth/v1", key

    def call(self, path, body, *, method="POST", grant=None, fallback="AUTH_UNAVAILABLE"):
        headers = {"apikey": self.key}
        if grant:
            headers["Authorization"] = "Bearer " + grant
        try:
            result = httpx.request(method, self.url + path, json=body, headers=headers, timeout=12)
        except httpx.HTTPError:
            raise ProviderError("AUTH_UNAVAILABLE") from None
        if result.status_code >= 500 or result.status_code < 200 or 300 <= result.status_code < 400:
            raise ProviderError("AUTH_UNAVAILABLE")
        if result.status_code == 429:
            raise ProviderError("RATE_LIMITED", 429)
        if result.status_code >= 400:
            try:
                data = result.json()
                code = data.get("error_code") or data.get("code") if isinstance(data, dict) else None
            except ValueError:
                code = None
            if code in {"user_already_exists", "email_exists", "user_not_found"} and path in {"/signup", "/resend", "/recover"}:
                return {}
            if code == "email_not_confirmed" and path.startswith("/token"):
                raise ProviderError("EMAIL_UNVERIFIED", 403)
            if code in {"email_provider_disabled", "signup_disabled", "email_address_not_authorized", "unexpected_failure"}:
                raise ProviderError("AUTH_UNAVAILABLE")
            if code in {"weak_password", "same_password", "validation_failed", "email_address_invalid"}:
                raise ProviderError("INVALID_INPUT", 422)
            if fallback == "AUTH_UNAVAILABLE":
                raise ProviderError(fallback)
            if method == "PUT" and code not in {"session_not_found", "bad_jwt", "no_authorization"}:
                raise ProviderError("AUTH_UNAVAILABLE")
            raise ProviderError(fallback, 401 if fallback == "INVALID_CREDENTIALS" else 400)
        if not result.content:
            return {}
        try:
            body = result.json()
        except ValueError:
            raise ProviderError("AUTH_UNAVAILABLE") from None
        if not isinstance(body, dict):
            raise ProviderError("AUTH_UNAVAILABLE")
        return body

    def identity(self, data):
        user = data.get("user")
        if not isinstance(user, dict) or not all(isinstance(user.get(k), str) and user[k] for k in ("id", "email", "email_confirmed_at")):
            raise ProviderError("AUTH_UNAVAILABLE")
        grant = data.get("access_token", "")
        return Identity(self.name, user["id"], user["email"], grant if isinstance(grant, str) else "")

    def register(self, email, password):
        self.call("/signup", {"email": email, "password": password})

    def resend(self, email):
        self.call("/resend", {"email": email, "type": "signup"})

    def forgot(self, email):
        self.call("/recover", {"email": email})

    def login(self, email, password):
        return self.identity(self.call("/token?grant_type=password", {"email": email, "password": password},
                                       fallback="INVALID_CREDENTIALS"))

    def verify(self, token, purpose):
        return self.identity(self.call("/verify", {"type": purpose, "token_hash": token}, fallback="LINK_INVALID_OR_USED"))

    def reset(self, identity, password):
        if not identity.grant:
            raise ProviderError("LINK_INVALID_OR_USED", 400)
        self.call("/user", {"password": password}, method="PUT", grant=identity.grant, fallback="LINK_INVALID_OR_USED")


def identity_provider():
    url, key = os.getenv("XINGLV_SUPABASE_URL"), os.getenv("XINGLV_SUPABASE_KEY")
    if not url or not key:
        raise HTTPException(503, "IDENTITY_NOT_CONFIGURED")
    return SupabaseIdentity(url, key)


class EmailBody(BaseModel):
    email: Annotated[str, Field(max_length=254)]

    @field_validator("email")
    @classmethod
    def normalize(cls, value):
        value = value.strip().casefold()
        if not EMAIL.fullmatch(value):
            raise ValueError("邮箱格式不正确")
        return value


class Credentials(EmailBody):
    password: Annotated[str, Field(min_length=1, max_length=256)]


class Registration(EmailBody):
    password: Annotated[str, Field(min_length=8, max_length=256)]


class VerifyBody(BaseModel):
    verification_token: Annotated[str, Field(min_length=1, max_length=2048)]


class ResetBody(BaseModel):
    recovery_token: Annotated[str, Field(min_length=1, max_length=2048)]
    new_password: Annotated[str, Field(min_length=8, max_length=256)]


def authenticate_call(method, *args):
    try:
        return method(*args)
    except ProviderError as exc:
        headers = {"Retry-After": "60"} if exc.status == 429 else None
        raise HTTPException(exc.status, exc.code, headers=headers) from None


def rate_limit(request, action, email=None):
    from app import db
    secret = os.getenv("XINGLV_AUTH_RATE_SECRET")
    # A durable random key avoids using a publishable provider key as an email/IP HMAC key.
    now = int(time.time())
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not secret:
            conn.execute("INSERT OR IGNORE INTO auth_settings(key,value) VALUES('rate_secret',?)", (secrets.token_hex(32),))
            secret = conn.execute("SELECT value FROM auth_settings WHERE key='rate_secret'").fetchone()[0]
        window = now // 60 * 60
        buckets = [(action, "ip:" + (request.client.host if request.client else "unknown"), 25)]
        if email:
            buckets.append((action, "email:" + email, 6))
            if action in {"register", "email_resend", "password_forgot"}:
                buckets.append(("mail", "email:" + email, 1))
        blocked = False
        for kind, subject, limit in buckets:
            hashed = hmac.new(secret.encode(), subject.encode(), hashlib.sha256).hexdigest()
            count = conn.execute("""INSERT INTO auth_request_limits(action,subject_digest,window_start) VALUES(?,?,?)
                ON CONFLICT(action,subject_digest,window_start) DO UPDATE SET attempt_count=attempt_count+1
                RETURNING attempt_count""", (kind, hashed, window)).fetchone()[0]
            blocked |= count > limit
        conn.execute("DELETE FROM auth_request_limits WHERE window_start < ?", (now - 3600,))
    if blocked:
        raise HTTPException(429, "RATE_LIMITED", headers={"Retry-After": str(window + 60 - now)})


def user_by_identity(conn, identity):
    return conn.execute("""SELECT u.* FROM users u JOIN user_identities i ON i.user_id=u.id
        WHERE i.provider=? AND i.provider_subject=?""", (identity.provider, identity.subject)).fetchone()


def ensure_user(conn, identity):
    account = user_by_identity(conn, identity)
    now = int(time.time())
    if account is None:
        user_id = uuid.uuid4().hex
        conn.execute("INSERT INTO users(id,created_at) VALUES(?,?)", (user_id, now))
        conn.execute("""INSERT INTO user_identities(provider,provider_subject,user_id,email,email_lookup,verified_at)
            VALUES(?,?,?,?,?,?)""", (identity.provider, identity.subject, user_id, identity.email,
                                      identity.email.casefold(), now))
        return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    conn.execute("""UPDATE user_identities SET email=?,email_lookup=?,verified_at=CASE WHEN email<>? THEN ? ELSE verified_at END
        WHERE provider=? AND provider_subject=?""", (identity.email, identity.email.casefold(), identity.email, now,
                                                     identity.provider, identity.subject))
    return account


def issue_session(conn, account):
    if account["status"] != "active" or account["reset_state"] != "idle":
        raise HTTPException(409, "SIGN_IN_RETRY")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    conn.execute("""INSERT INTO auth_sessions(token_digest,user_id,session_epoch,created_at,expires_at)
        VALUES(?,?,?,?,?)""", (digest(token), account["id"], account["session_epoch"], now, now + SESSION_SECONDS))
    return token


def session_response(request, response, identity, account, token):
    response.set_cookie(cookie_name(request), token, max_age=SESSION_SECONDS, httponly=True, samesite="lax",
                        secure=secure_cookie(request), path="/")
    return {"user": {"id": account["id"], "email": identity.email}, "csrf_token": csrf(token)}


@router.post("/register", status_code=202)
def register(body: Registration, request: Request):
    check_origin(request)
    rate_limit(request, "register", body.email)
    authenticate_call(identity_provider().register, body.email, body.password)
    return {"status": "check_email"}


@router.post("/email/resend", status_code=202)
def resend(body: EmailBody, request: Request):
    check_origin(request)
    rate_limit(request, "email_resend", body.email)
    authenticate_call(identity_provider().resend, body.email)
    return {"status": "check_email"}


@router.post("/password/forgot", status_code=202)
def forgot(body: EmailBody, request: Request):
    check_origin(request)
    rate_limit(request, "password_forgot", body.email)
    authenticate_call(identity_provider().forgot, body.email)
    return {"status": "check_email"}


@router.post("/email/verify")
def verify(body: VerifyBody, request: Request, response: Response):
    from app import db
    check_origin(request)
    rate_limit(request, "email_verify")
    identity = authenticate_call(identity_provider().verify, body.verification_token, "email")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if user_by_identity(conn, identity):
            return {"status": "verified_sign_in_required"}
        account = ensure_user(conn, identity)
        token = issue_session(conn, account)
    return session_response(request, response, identity, account, token)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    from app import db
    check_origin(request)
    rate_limit(request, "login", body.email)
    provider = identity_provider()
    with db() as conn:
        known = {row["id"]: row["session_epoch"] for row in conn.execute("""
            SELECT u.id,u.session_epoch FROM users u JOIN user_identities i ON i.user_id=u.id
            WHERE i.provider=? AND i.email_lookup=? AND u.reset_state='idle'
        """, (provider.name, body.email))}
    identity = authenticate_call(provider.login, body.email, body.password)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = user_by_identity(conn, identity)
        if existing and known.get(existing["id"]) != existing["session_epoch"]:
            raise HTTPException(409, "SIGN_IN_RETRY")
        account = ensure_user(conn, identity)
        token = issue_session(conn, account)
    return session_response(request, response, identity, account, token)


@router.get("/me")
def me(request: Request, actor: Actor = Depends(current_user)):
    return {"user": {"id": actor.id, "email": actor.email}, "csrf_token": csrf(request.cookies[cookie_name(request)])}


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


@router.post("/password/reset", status_code=204)
def reset(body: ResetBody, request: Request):
    from app import db
    check_origin(request)
    rate_limit(request, "password_reset")
    provider = identity_provider()
    identity = authenticate_call(provider.verify, body.recovery_token, "recovery")
    operation = uuid.uuid4().hex
    now = int(time.time())
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        account = ensure_user(conn, identity)
        changed = conn.execute("""UPDATE users SET reset_state='pending',reset_operation_id=?,session_epoch=session_epoch+1
                                 WHERE id=? AND reset_state='idle' AND status='active'""",
                               (operation, account["id"])).rowcount
        if changed != 1:
            raise HTTPException(409, "RESET_IN_PROGRESS")
        conn.execute("INSERT INTO auth_recoveries(operation_id,user_id,started_at,updated_at) VALUES(?,?,?,?)",
                     (operation, account["id"], now, now))
    state = "succeeded"
    error = None
    try:
        provider.reset(identity, body.new_password)
    except ProviderError as exc:
        error = exc
        state = "unknown" if exc.status >= 500 else "failed"
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE auth_recoveries SET state=?,updated_at=? WHERE operation_id=?",
                     (state, int(time.time()), operation))
        if state == "unknown":
            conn.execute("UPDATE users SET reset_state='unknown' WHERE id=? AND reset_operation_id=?",
                         (account["id"], operation))
        else:
            conn.execute("UPDATE users SET reset_state='idle',reset_operation_id=NULL WHERE id=? AND reset_operation_id=?",
                         (account["id"], operation))
    if error:
        raise HTTPException(error.status, "RESET_OUTCOME_UNKNOWN" if state == "unknown" else error.code)
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(request), path="/", secure=secure_cookie(request), httponly=True, samesite="lax")
    return response
