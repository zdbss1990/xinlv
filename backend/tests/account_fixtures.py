"""Local account/session fixtures, used only against disposable test databases."""
import sqlite3
import time

from fastapi.testclient import TestClient as FastAPITestClient

from access import COOKIE, csrf, digest


def seed(conn, user_id="fixture-user"):
    now = int(time.time())
    token = "temporary-test-cookie:" + user_id
    conn.execute("INSERT OR IGNORE INTO users(id,created_at) VALUES(?,?)", (user_id, now))
    conn.execute("""INSERT OR IGNORE INTO user_identities(provider,provider_subject,user_id,email,email_lookup,verified_at)
        VALUES('test-fixture',?,?,?,?,?)""", (user_id, user_id, f"{user_id}@example.test", f"{user_id}@example.test", now))
    conn.execute("INSERT OR REPLACE INTO auth_sessions(token_digest,user_id,session_epoch,created_at,expires_at) VALUES(?,?,0,?,?)",
                 (digest(token), user_id, now, now + 3600))
    return token


def authenticate(client, database, *, user_id="fixture-user"):
    with sqlite3.connect(database) as conn:
        token = seed(conn, user_id)
    client.cookies.set(COOKIE, token)
    client.headers.update({"Origin": str(client.base_url).rstrip("/"), "X-Xinglv-Request": "1", "X-CSRF-Token": csrf(token)})
    return token


class TestClient(FastAPITestClient):
    def __enter__(self):
        import app
        super().__enter__()
        authenticate(self, app.DATABASE)
        return self
