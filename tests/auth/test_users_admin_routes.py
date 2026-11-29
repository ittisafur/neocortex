"""Admin user management + demo expiry login via `neocortex.auth.routes`."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from neocortex.auth.password import hash_password
from neocortex.auth.routes import handle
from neocortex.auth.sessions import new_expiry
from neocortex.db.d1 import D1
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo

_ROOT = Path(__file__).resolve().parents[2]
_INIT_SQL = (_ROOT / "infra" / "migrations" / "0001_init.sql").read_text()
# Auth fixtures have users but not campaigns; apply users half of 0007 only.
_RBAC_USERS_SQL = (
    "ALTER TABLE users ADD COLUMN expires_at TEXT NOT NULL DEFAULT '';"
)


class _FakeD1Result:
    def __init__(self, cur: sqlite3.Cursor) -> None:
        self.success = True
        self.results: list[dict] = []
        self.meta = {"changes": cur.rowcount, "last_row_id": cur.lastrowid}


class _FakeD1Stmt:
    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_FakeD1Stmt":
        for i, value in enumerate(params):
            assert value is not None, f"None bound at position {i} for SQL: {self._sql!r}"
        self._params = params
        return self

    async def run(self) -> _FakeD1Result:
        cur = self._conn.execute(self._sql, self._params)
        self._conn.commit()
        result = _FakeD1Result(cur)
        if self._sql.strip().upper().startswith("SELECT"):
            result.results = [dict(row) for row in cur.fetchall()]
        return result

    async def first(self) -> dict | None:
        cur = self._conn.execute(self._sql, self._params)
        row = cur.fetchone()
        return dict(row) if row else None


class FakeRawD1:
    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        if conn is None:
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            conn.executescript(_INIT_SQL)
            conn.executescript(_RBAC_USERS_SQL)
            conn.commit()
        self._conn = conn

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self._conn, sql)


class FakeRequest:
    def __init__(
        self,
        *,
        headers: dict | None = None,
        body: dict | None = None,
    ) -> None:
        self.headers = headers or {}
        self._body = body

    async def json(self) -> dict:
        return self._body or {}

    async def text(self) -> str:
        return json.dumps(self._body or {})


class FakeEnv:
    def __init__(self, db: FakeRawD1 | None = None) -> None:
        self.DB = db if db is not None else FakeRawD1()


async def _seed_admin(
    env: FakeEnv,
    *,
    email: str = "admin@example.com",
    password: str = "admin-pass",
    role: str = "admin",
    user_id: str = "admin1",
) -> str:
    users = UsersRepo(D1(env.DB))
    await users.create(
        id=user_id,
        email=email,
        name="Admin",
        password_hash=hash_password(password),
        role=role,
    )
    token = "sess-admin-token"
    await SessionsRepo(D1(env.DB)).create(
        user_id=user_id,
        token=token,
        expires_at=new_expiry(),
    )
    return token


def _session_headers(token: str) -> dict[str, str]:
    return {"cookie": f"session={token}"}


@pytest.mark.asyncio
async def test_list_users_requires_admin_session():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/api/auth/users", "GET")
    assert resp is not None
    assert resp.status == 401


@pytest.mark.asyncio
async def test_list_and_create_and_delete_users():
    env = FakeEnv()
    token = await _seed_admin(env)

    list_resp = await handle(
        FakeRequest(headers=_session_headers(token)),
        env,
        "/api/auth/users",
        "GET",
    )
    assert list_resp.status == 200
    listed = json.loads(list_resp.body)
    assert listed["ok"] is True
    assert len(listed["users"]) == 1
    assert "password_hash" not in listed["users"][0]
    assert "expires_at" in listed["users"][0]

    create_resp = await handle(
        FakeRequest(
            headers=_session_headers(token),
            body={
                "email": "demo@example.com",
                "name": "Demo",
                "password": "demo-pass",
                "role": "demo",
            },
        ),
        env,
        "/api/auth/users",
        "POST",
    )
    assert create_resp.status == 201
    created = json.loads(create_resp.body)
    assert created["ok"] is True
    assert created["user"]["role"] == "demo"
    assert created["user"]["expires_at"] != ""
    demo_id = created["user"]["id"]

    delete_resp = await handle(
        FakeRequest(headers=_session_headers(token)),
        env,
        f"/api/auth/users/{demo_id}",
        "DELETE",
    )
    assert delete_resp.status == 200
    assert json.loads(delete_resp.body) == {"ok": True}
    assert await UsersRepo(D1(env.DB)).get_by_id(demo_id) is None


@pytest.mark.asyncio
async def test_admin_cannot_create_superadmin():
    env = FakeEnv()
    token = await _seed_admin(env, role="admin")
    resp = await handle(
        FakeRequest(
            headers=_session_headers(token),
            body={
                "email": "sa@example.com",
                "name": "SA",
                "password": "x",
                "role": "superadmin",
            },
        ),
        env,
        "/api/auth/users",
        "POST",
    )
    assert resp.status == 403


@pytest.mark.asyncio
async def test_admin_cannot_delete_superadmin():
    env = FakeEnv()
    token = await _seed_admin(env, role="admin", user_id="admin1")
    await UsersRepo(D1(env.DB)).create(
        id="sa1",
        email="sa@example.com",
        name="SA",
        password_hash=hash_password("x"),
        role="superadmin",
    )
    resp = await handle(
        FakeRequest(headers=_session_headers(token)),
        env,
        "/api/auth/users/sa1",
        "DELETE",
    )
    assert resp.status == 403


@pytest.mark.asyncio
async def test_cannot_delete_self():
    env = FakeEnv()
    token = await _seed_admin(env, user_id="admin1")
    resp = await handle(
        FakeRequest(headers=_session_headers(token)),
        env,
        "/api/auth/users/admin1",
        "DELETE",
    )
    assert resp.status == 400
    assert json.loads(resp.body)["error"] == "cannot delete self"


@pytest.mark.asyncio
async def test_login_rejects_expired_demo_and_deletes_user():
    env = FakeEnv()
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    await UsersRepo(D1(env.DB)).create(
        id="demo1",
        email="demo@example.com",
        name="Demo",
        password_hash=hash_password("demo-pass"),
        role="demo",
        expires_at=past,
    )
    resp = await handle(
        FakeRequest(body={"email": "demo@example.com", "password": "demo-pass"}),
        env,
        "/api/auth/login",
        "POST",
    )
    assert resp.status == 403
    body = json.loads(resp.body)
    assert body["error"] == "demo_expired"
    assert await UsersRepo(D1(env.DB)).get_by_id("demo1") is None


@pytest.mark.asyncio
async def test_demo_users_alias_creates_demo_role():
    env = FakeEnv()
    token = await _seed_admin(env)
    resp = await handle(
        FakeRequest(
            headers=_session_headers(token),
            body={"email": "d2@example.com", "name": "D2", "password": "x"},
        ),
        env,
        "/api/auth/demo-users",
        "POST",
    )
    assert resp.status == 201
    body = json.loads(resp.body)
    assert body["user"]["role"] == "demo"
    assert body["user"]["expires_at"] != ""
