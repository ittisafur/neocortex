"""Foundation checks for the FastAPI app: JSON, 404/405, auth-before-body, docs, logs, bridge."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, StrictStr

from neocortex.api.app import app
from neocortex.api.deps import require_operator
from neocortex.api.errors import ErrorStyle, domain_router
from neocortex.auth.sessions import new_expiry
from neocortex.db.session import Database
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from support import call

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_api_foundation", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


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
    def __init__(self) -> None:
        engine = _support.make_engine()
        self._inner = _support.make_binding(engine)
        self.sqlalchemy_engine = engine
        self._conn = self._inner._conn

    def prepare(self, sql: str) -> Any:
        return self._inner.prepare(sql)


class FakeRequest:
    def __init__(
        self,
        *,
        headers: dict | None = None,
        body: Any = None,
        url: str = "",
    ) -> None:
        self.headers = headers or {}
        self._body = body
        self.url = url

    async def json(self) -> Any:
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body

    async def text(self) -> str:
        if self._body is None:
            return ""
        if isinstance(self._body, str):
            return self._body
        return json.dumps(self._body)


class FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1()
        self.AGENT_API_TOKEN = "test-agent-token"
        self.ENVIRONMENT = "test"


class _ProbeBody(BaseModel):
    name: StrictStr


def _ensure_probe_route() -> None:
    if getattr(app.state, "probe_mounted", False):
        return
    probe = domain_router(
        errors=ErrorStyle(shape="ok_error"),
        auth=require_operator,
    )

    @probe.post("/api/_probe/validate")
    async def probe_validate(body: _ProbeBody) -> dict:
        return {"ok": True, "name": body.name}

    app.include_router(probe)
    catch_alls = [
        route
        for route in app.router.routes
        if getattr(route, "path", "") == "/{full_path:path}"
    ]
    for route in catch_alls:
        app.router.routes.remove(route)
        app.router.routes.append(route)
    app.state.probe_mounted = True


_ensure_probe_route()


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


async def _admin_cookie(env: FakeEnv) -> str:
    db = Database(env.DB)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)
    await users.create(
        id="admin1",
        email="admin@example.com",
        password_hash="x",
        role="admin",
    )
    token = "admin-session-token"
    await sessions.create(user_id="admin1", token=token, expires_at=new_expiry())
    return token


@pytest.mark.asyncio
async def test_json_spacing_matches_json_dumps():
    env = FakeEnv()
    response = await call(FakeRequest(), env, "/api/health", "GET")
    assert response.status == 200
    assert '"ok": true' in response.body
    assert response.body == json.dumps(json.loads(response.body))


@pytest.mark.asyncio
async def test_unknown_path_and_wrong_method_are_404_not_found():
    env = FakeEnv()
    missing = await call(FakeRequest(), env, "/api/does-not-exist", "GET")
    assert missing.status == 404
    assert json.loads(missing.body) == {
        "error": "not found",
        "path": "/api/does-not-exist",
    }

    wrong = await call(
        FakeRequest(headers=_auth_headers(env)), env, "/api/llm/budget", "POST"
    )
    assert wrong.status == 404
    assert json.loads(wrong.body) == {
        "error": "not found",
        "path": "/api/llm/budget",
    }


@pytest.mark.asyncio
async def test_bad_json_without_auth_is_401():
    env = FakeEnv()
    response = await call(
        FakeRequest(body="{not-json"),
        env,
        "/api/_probe/validate",
        "POST",
    )
    assert response.status == 401
    assert json.loads(response.body) == {"error": "unauthorized"}


@pytest.mark.asyncio
async def test_bad_json_with_auth_uses_domain_invalid_json_body():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{not-json"),
        env,
        "/api/_probe/validate",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid json body"}


@pytest.mark.asyncio
async def test_docs_require_admin_session():
    env = FakeEnv()
    unauth = await call(FakeRequest(), env, "/api/docs", "GET")
    assert unauth.status == 401

    machine = await call(
        FakeRequest(headers=_auth_headers(env)), env, "/api/openapi.json", "GET"
    )
    assert machine.status == 401

    token = await _admin_cookie(env)
    docs = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/docs",
        "GET",
    )
    assert docs.status == 200
    spec = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/openapi.json",
        "GET",
    )
    assert spec.status == 200
    assert "openapi" in json.loads(spec.body)


@pytest.mark.asyncio
async def test_request_logging_fields(capsys):
    env = FakeEnv()
    response = await call(FakeRequest(), env, "/api/health", "GET")
    assert response.status == 200
    captured = capsys.readouterr()
    events = []
    for line in captured.out.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    request_events = [e for e in events if e.get("event") == "request"]
    assert request_events
    logged = request_events[-1]
    assert logged["method"] == "GET"
    assert logged["path"] == "/api/health"
    assert logged["status"] == 200
    assert "handler" in logged
    assert "duration_ms" in logged


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path,method",
    [
        ("/api/auth/me", "GET"),
        ("/api/profiles", "GET"),
        ("/api/knowledge/search", "POST"),
        ("/api/campaigns/from-icp", "POST"),
        ("/api/campaigns", "GET"),
        ("/internal/settings", "GET"),
        ("/webhooks/zadarma", "GET"),
        ("/api/call-tasks", "GET"),
    ],
)
async def test_legacy_paths_reachable_through_bridge(path, method):
    env = FakeEnv()
    response = await call(FakeRequest(), env, path, method)
    body = json.loads(response.body) if response.body else {}
    assert not (
        response.status == 404
        and body == {"error": "not found", "path": path}
    ), f"{method} {path} fell through the bridge: {response.status} {response.body}"
