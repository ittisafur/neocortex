"""Admin user management + demo expiry login via `neocortex.auth.routes`."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from neocortex.auth.password import hash_password
from neocortex.auth.roles import SUPERADMIN_EMAIL
from neocortex.auth.routes import handle
from neocortex.auth.sessions import new_expiry
from neocortex.db.d1 import D1
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location("neocortex_test_db_support_admin", _SUPPORT_PATH)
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
        password_hash=await hash_password(password),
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
        password_hash=await hash_password("x"),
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
        password_hash=await hash_password("demo-pass"),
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


async def _create_user_as(
    env: FakeEnv, token: str, body: dict[str, Any], path: str = "/api/auth/users"
):
    return await handle(
        FakeRequest(headers=_session_headers(token), body=body),
        env,
        path,
        "POST",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "email",
    [
        SUPERADMIN_EMAIL,
        SUPERADMIN_EMAIL.upper(),
        SUPERADMIN_EMAIL.capitalize(),
        f"  {SUPERADMIN_EMAIL.title()}  ",
    ],
)
@pytest.mark.parametrize("role", ["operator", "admin", "demo"])
async def test_admin_cannot_claim_reserved_superadmin_email(email, role):
    """Regression: an admin could create `ME@...` (any case) and the email
    match in is_superadmin would make that account a superadmin."""
    env = FakeEnv()
    token = await _seed_admin(env, role="admin")
    resp = await _create_user_as(
        env, token, {"email": email, "name": "x", "password": "pw", "role": role}
    )
    assert resp.status == 403
    assert await UsersRepo(D1(env.DB)).get_by_email(SUPERADMIN_EMAIL) is None
    assert await UsersRepo(D1(env.DB)).count() == 1


@pytest.mark.asyncio
async def test_admin_cannot_claim_reserved_email_via_demo_alias():
    env = FakeEnv()
    token = await _seed_admin(env, role="admin")
    resp = await _create_user_as(
        env,
        token,
        {"email": SUPERADMIN_EMAIL.upper(), "name": "x", "password": "pw"},
        path="/api/auth/demo-users",
    )
    assert resp.status == 403


@pytest.mark.asyncio
async def test_superadmin_can_create_reserved_email_and_superadmins():
    env = FakeEnv()
    token = await _seed_admin(env, role="superadmin")
    resp = await _create_user_as(
        env,
        token,
        {"email": SUPERADMIN_EMAIL.upper(), "password": "pw", "role": "superadmin"},
    )
    assert resp.status == 201
    user = json.loads(resp.body)["user"]
    assert user["email"] == SUPERADMIN_EMAIL
    assert user["role"] == "superadmin"


@pytest.mark.asyncio
async def test_create_user_normalizes_email_and_rejects_case_duplicates():
    env = FakeEnv()
    token = await _seed_admin(env)
    resp = await _create_user_as(
        env, token, {"email": "  New.User@Example.COM ", "password": "pw"}
    )
    assert resp.status == 201
    assert json.loads(resp.body)["user"]["email"] == "new.user@example.com"

    dup = await _create_user_as(
        env, token, {"email": "NEW.USER@example.com", "password": "pw"}
    )
    assert dup.status == 409

    # Seeded admin is admin@example.com; a case variant is the same account.
    dup_admin = await _create_user_as(
        env, token, {"email": "Admin@Example.com", "password": "pw"}
    )
    assert dup_admin.status == 409


@pytest.mark.asyncio
async def test_create_user_rejects_blank_email():
    env = FakeEnv()
    token = await _seed_admin(env)
    resp = await _create_user_as(env, token, {"email": "   ", "password": "pw"})
    assert resp.status == 400


@pytest.mark.asyncio
async def test_login_is_case_insensitive_on_email():
    env = FakeEnv()
    await _seed_admin(env, email="admin@example.com", password="admin-pass")
    resp = await handle(
        FakeRequest(body={"email": "  ADMIN@Example.com ", "password": "admin-pass"}),
        env,
        "/api/auth/login",
        "POST",
    )
    assert resp.status == 200
    assert json.loads(resp.body)["user"]["email"] == "admin@example.com"


@pytest.mark.asyncio
async def test_get_by_email_matches_legacy_mixed_case_rows():
    env = FakeEnv()
    conn = env.DB._conn
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES ('legacy', 'Legacy@Example.com', '', 'x:y', 'operator', '', '')"
    )
    conn.commit()
    row = await UsersRepo(D1(env.DB)).get_by_email("legacy@example.COM")
    assert row is not None and row["id"] == "legacy"


@pytest.mark.asyncio
async def test_reserved_email_admin_cannot_mint_superadmin():
    """An admin-role account holding the reserved address gets no superadmin
    powers: create-user authorization reads the stored role, not the email."""
    env = FakeEnv()
    token = await _seed_admin(env, email=SUPERADMIN_EMAIL, role="admin")
    resp = await _create_user_as(
        env, token, {"email": "x@example.com", "password": "pw", "role": "superadmin"}
    )
    assert resp.status == 403


def test_migration_0008_promotes_only_exact_owner_address():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_INIT_SQL)
    conn.executemany(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, '', 'x:y', 'admin', '', '')",
        [("owner", SUPERADMIN_EMAIL), ("lookalike", SUPERADMIN_EMAIL.upper())],
    )
    conn.executescript(
        (_ROOT / "infra" / "migrations" / "0008_superadmin_role.sql").read_text()
    )
    roles = {r["id"]: r["role"] for r in conn.execute("SELECT id, role FROM users")}
    assert roles == {"owner": "superadmin", "lookalike": "admin"}


def _raw_user(conn, user_id: str, email: str, created_at: str, role: str = "operator") -> None:
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, '', 'x:y', ?, ?, ?)",
        (user_id, email, role, created_at, created_at),
    )
    conn.commit()


@pytest.mark.asyncio
async def test_get_by_email_prefers_exact_normalized_match_over_older_lookalike():
    env = FakeEnv()
    conn = env.DB._conn
    _raw_user(conn, "lookalike", "Dup@Example.com", "2026-01-01T00:00:00+00:00")
    _raw_user(conn, "exact", "dup@example.com", "2026-06-01T00:00:00+00:00")
    for query in ("dup@example.com", "DUP@EXAMPLE.COM", " Dup@example.com "):
        row = await UsersRepo(D1(env.DB)).get_by_email(query)
        assert row is not None and row["id"] == "exact"


@pytest.mark.asyncio
async def test_get_by_email_falls_back_to_oldest_lookalike():
    env = FakeEnv()
    conn = env.DB._conn
    _raw_user(conn, "newer", "DUP@example.com", "2026-06-01T00:00:00+00:00")
    _raw_user(conn, "older", "Dup@example.com", "2026-01-01T00:00:00+00:00")
    row = await UsersRepo(D1(env.DB)).get_by_email("dup@example.com")
    assert row is not None and row["id"] == "older"


async def _session_count(env: FakeEnv, user_id: str) -> int:
    row = await D1(env.DB).first(
        "SELECT COUNT(*) AS n FROM sessions WHERE user_id = ?", user_id
    )
    return int(row["n"])


@pytest.mark.asyncio
async def test_set_role_revokes_all_sessions_of_that_user_only():
    env = FakeEnv()
    await _seed_admin(env, user_id="admin1")
    await SessionsRepo(D1(env.DB)).create(
        user_id="admin1", token="second-device", expires_at=new_expiry()
    )
    await UsersRepo(D1(env.DB)).create(
        id="other", email="other@example.com", password_hash="x:y"
    )
    await SessionsRepo(D1(env.DB)).create(
        user_id="other", token="other-tok", expires_at=new_expiry()
    )
    assert await _session_count(env, "admin1") == 2

    await UsersRepo(D1(env.DB)).set_role("admin1", "operator")

    assert await _session_count(env, "admin1") == 0
    assert await _session_count(env, "other") == 1
    me = await handle(
        FakeRequest(headers=_session_headers("sess-admin-token")),
        env,
        "/api/auth/me",
        "GET",
    )
    assert me.status == 401


@pytest.mark.asyncio
async def test_set_password_hash_revokes_all_sessions():
    env = FakeEnv()
    await _seed_admin(env, user_id="admin1")
    await UsersRepo(D1(env.DB)).set_password_hash("admin1", await hash_password("new"))
    assert await _session_count(env, "admin1") == 0


def _migrated_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_INIT_SQL)
    return conn


_MIGRATION_0009 = (
    _ROOT / "infra" / "migrations" / "0009_users_email_lower_unique.sql"
).read_text()


def test_migration_0009_normalizes_emails_and_enforces_ci_uniqueness():
    conn = _migrated_conn()
    conn.executemany(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, '', 'x:y', 'operator', '', '')",
        [("a", "  Alice@Example.COM "), ("b", "bob@example.com")],
    )
    conn.executescript(_MIGRATION_0009)
    emails = {r["id"]: r["email"] for r in conn.execute("SELECT id, email FROM users")}
    assert emails == {"a": "alice@example.com", "b": "bob@example.com"}
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
            "VALUES ('c', 'BOB@example.com', '', 'x:y', 'operator', '', '')"
        )


def test_migration_0009_fails_loudly_on_duplicates_without_deleting():
    conn = _migrated_conn()
    conn.executemany(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, '', 'x:y', 'operator', '', '')",
        [("a", "dup@example.com"), ("b", "DUP@example.com")],
    )
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.executescript(_MIGRATION_0009)
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
