"""Tests for `POST /api/auth/seed` via FastAPI `call(...)`."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle
from neocortex.db.session import Database
from neocortex.db.repos.users import UsersRepo

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location("neocortex_test_db_support_seed", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)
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
        self.sqlalchemy_engine = _support.engine_from_connection(self._conn)

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self._conn, sql)


class FakeRequest:
    def __init__(self, headers: dict | None = None) -> None:
        self.headers = headers or {}


class FakeEnv:
    def __init__(
        self,
        *,
        seed_password: str | None = "seed-secret",
        db: FakeRawD1 | None = None,
    ) -> None:
        self.DB = db if db is not None else FakeRawD1()
        if seed_password is not None:
            self.SEED_ADMIN_PASSWORD = seed_password


@pytest.mark.asyncio
async def test_seed_returns_none_for_unowned_path():
    env = FakeEnv()
    other = await handle(FakeRequest(), env, "/api/other", "POST")
    assert other.status == 404
    assert json.loads(other.body) == {"error": "not found", "path": "/api/other"}
    wrong_method = await handle(FakeRequest(), env, "/api/auth/seed", "GET")
    assert wrong_method.status == 404
    assert json.loads(wrong_method.body) == {
        "error": "not found",
        "path": "/api/auth/seed",
    }


@pytest.mark.asyncio
async def test_seed_503_when_password_not_configured():
    env = FakeEnv(seed_password="")
    # Empty string is falsy — same as missing attr for the handler check.
    del env.SEED_ADMIN_PASSWORD
    resp = await handle(FakeRequest(), env, "/api/auth/seed", "POST")
    assert resp is not None
    assert resp.status == 503
    assert json.loads(resp.body)["ok"] is False


@pytest.mark.asyncio
async def test_seed_401_without_bearer():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/api/auth/seed", "POST")
    assert resp.status == 401


@pytest.mark.asyncio
async def test_seed_401_with_wrong_bearer():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(headers={"authorization": "Bearer wrong"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 401


@pytest.mark.asyncio
async def test_seed_creates_admin_when_users_empty():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    body = json.loads(resp.body)
    assert body == {"ok": True, "seeded": True}
    assert await UsersRepo(Database(env.DB)).count() == 1


@pytest.mark.asyncio
async def test_seed_creates_admin_when_other_users_exist():
    env = FakeEnv()
    await UsersRepo(Database(env.DB)).create(
        email="existing@example.com",
        name="Existing",
        password_hash="x:y",
        role="operator",
    )
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    assert json.loads(resp.body) == {"ok": True, "seeded": True}
    assert await UsersRepo(Database(env.DB)).count() == 2


@pytest.mark.asyncio
async def test_seed_syncs_password_when_admin_exists():
    from neocortex.auth.password import hash_password, verify_password

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = "admin@neocortex.local"
    await UsersRepo(Database(env.DB)).create(
        email="admin@neocortex.local",
        name="Admin",
        password_hash=await hash_password("old-password"),
        role="admin",
    )
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    body = json.loads(resp.body)
    assert body == {"ok": True, "seeded": False, "password_synced": True}
    user = await UsersRepo(Database(env.DB)).get_by_email("admin@neocortex.local")
    assert user is not None
    assert await verify_password(env.SEED_ADMIN_PASSWORD, user["password_hash"])


@pytest.mark.asyncio
async def test_seed_normalizes_email_and_maps_reserved_address_to_superadmin():
    from neocortex.auth.roles import SUPERADMIN_EMAIL

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = f"  {SUPERADMIN_EMAIL.upper()} "
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    user = await UsersRepo(Database(env.DB)).get_by_email(SUPERADMIN_EMAIL)
    assert user is not None
    assert user["email"] == SUPERADMIN_EMAIL
    assert user["role"] == "superadmin"


@pytest.mark.asyncio
async def test_seed_promotes_existing_reserved_admin_to_superadmin():
    from neocortex.auth.roles import SUPERADMIN_EMAIL

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = SUPERADMIN_EMAIL
    await UsersRepo(Database(env.DB)).create(
        email=SUPERADMIN_EMAIL, name="Owner", password_hash="x:y", role="admin"
    )
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    user = await UsersRepo(Database(env.DB)).get_by_email(SUPERADMIN_EMAIL)
    assert user is not None and user["role"] == "superadmin"


@pytest.mark.asyncio
async def test_seed_matches_existing_admin_case_insensitively():
    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = "Admin@Neocortex.Local"
    await UsersRepo(Database(env.DB)).create(
        email="admin@neocortex.local", name="Admin", password_hash="x:y", role="admin"
    )
    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    assert json.loads(resp.body)["seeded"] is False
    assert await UsersRepo(Database(env.DB)).count() == 1


def _insert_raw_user(env, user_id: str, email: str, role: str, password_hash: str) -> None:
    env.DB._conn.execute(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, '', ?, ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
        (user_id, email, password_hash, role),
    )
    env.DB._conn.commit()


@pytest.mark.asyncio
async def test_seed_refuses_to_promote_reserved_email_lookalike(capsys):
    from neocortex.auth.password import hash_password
    from neocortex.auth.roles import SUPERADMIN_EMAIL

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = SUPERADMIN_EMAIL
    old_hash = await hash_password("attacker-pass")
    _insert_raw_user(env, "evil", SUPERADMIN_EMAIL.upper(), "admin", old_hash)

    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 409
    assert json.loads(resp.body)["ok"] is False
    row = await UsersRepo(Database(env.DB)).get_by_id("evil")
    assert row["role"] == "admin"
    assert row["password_hash"] == old_hash
    assert row["email"] == SUPERADMIN_EMAIL.upper()
    assert await UsersRepo(Database(env.DB)).count() == 1
    assert "auth_seed_reserved_email_conflict" in capsys.readouterr().out


async def _sessions_for(env, user_id: str) -> int:
    row = env.DB._conn.execute(
        "SELECT COUNT(*) AS n FROM sessions WHERE user_id = ?", (user_id,)
    ).fetchone()
    return int(row["n"])


@pytest.mark.asyncio
async def test_seed_password_rotation_revokes_sessions():
    from neocortex.auth.password import hash_password
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.repos.sessions import SessionsRepo

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = "admin@neocortex.local"
    _insert_raw_user(env, "adm", "admin@neocortex.local", "admin", await hash_password("old"))
    await SessionsRepo(Database(env.DB)).create(user_id="adm", token="t1", expires_at=new_expiry())

    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert json.loads(resp.body)["password_synced"] is True
    assert await _sessions_for(env, "adm") == 0


@pytest.mark.asyncio
async def test_seed_with_unchanged_password_keeps_sessions():
    from neocortex.auth.password import hash_password
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.repos.sessions import SessionsRepo

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = "admin@neocortex.local"
    _insert_raw_user(
        env, "adm", "admin@neocortex.local", "admin", await hash_password(env.SEED_ADMIN_PASSWORD)
    )
    await SessionsRepo(Database(env.DB)).create(user_id="adm", token="t1", expires_at=new_expiry())

    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    assert json.loads(resp.body) == {"ok": True, "seeded": False, "password_synced": False}
    assert await _sessions_for(env, "adm") == 1


@pytest.mark.asyncio
async def test_seed_promotion_revokes_existing_sessions():
    from neocortex.auth.password import hash_password
    from neocortex.auth.roles import SUPERADMIN_EMAIL
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.repos.sessions import SessionsRepo

    env = FakeEnv()
    env.SEED_ADMIN_EMAIL = SUPERADMIN_EMAIL
    _insert_raw_user(
        env, "own", SUPERADMIN_EMAIL, "admin", await hash_password(env.SEED_ADMIN_PASSWORD)
    )
    await SessionsRepo(Database(env.DB)).create(user_id="own", token="t1", expires_at=new_expiry())

    resp = await handle(
        FakeRequest(headers={"authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}"}),
        env,
        "/api/auth/seed",
        "POST",
    )
    assert resp.status == 200
    row = await UsersRepo(Database(env.DB)).get_by_id("own")
    assert row["role"] == "superadmin"
    assert await _sessions_for(env, "own") == 0
