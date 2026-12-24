"""Round 3 review: query blanks, one session lookup, untested reverts, OpenAPI."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends
from pydantic import BaseModel, StrictStr, model_validator
from sqlalchemy import event
from workers import Response

from neocortex.api.app import app
from neocortex.api.deps import (
    get_env,
    json_body,
    query_model,
    require_admin,
    require_operator,
    session_user,
    viewer_scope,
)
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.auth.password import hash_password
from neocortex.auth.sessions import new_expiry
from neocortex.db.session import Database
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from support import call

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_api_round3", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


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


class FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1()
        self.AGENT_API_TOKEN = "test-agent-token"
        self.SCOUT_API_TOKEN = "test-scout-token"
        self.ENVIRONMENT = "test"
        self.DEMO_LIMIT = False


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


def _remount_catch_all() -> None:
    catch_alls = [
        route
        for route in app.router.routes
        if getattr(route, "path", "") == "/{full_path:path}"
    ]
    for route in catch_alls:
        app.router.routes.remove(route)
        app.router.routes.append(route)


class _Upload(BaseModel):
    filename: StrictStr
    content_base64: StrictStr


class _Inner(BaseModel):
    x: int


class _Nested(BaseModel):
    inner: _Inner
    name: StrictStr


class _ShiftQuery(BaseModel):
    range: str = "today"


class _IcpImport(BaseModel):
    icp_id: Any = None
    name: Any = None
    industry: Any = None

    @model_validator(mode="before")
    @classmethod
    def before_state(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not data.get("icp_id") or not isinstance(data.get("icp_id"), str):
            raise ValueError("icp_id required")
        name = data.get("name")
        if name is not None and (
            not isinstance(name, str) or not name.strip() or len(name) > 200
        ):
            raise ValueError("name must be a non-empty string (1-200 chars)")
        return data


def _ensure_round3_routes() -> None:
    if getattr(app.state, "round3_mounted", False):
        return

    query_router = domain_router(auth=require_operator)

    @query_router.get("/api/_r3/shift")
    async def shift(query: _ShiftQuery = query_model(_ShiftQuery)):
        return json_response({"range": query.range})

    scope_router = domain_router(auth=require_operator)

    @scope_router.get("/api/_r3/scope")
    async def scope_probe(
        user: dict | None = Depends(session_user),
        scope: tuple = Depends(viewer_scope),
    ):
        user_id, unrestricted = scope
        return json_response(
            {
                "user_id": None if user is None else user.get("id"),
                "scope_user_id": user_id,
                "unrestricted": unrestricted,
            }
        )

    open_router = domain_router()

    @open_router.get("/api/_r3/session-open")
    async def session_open(user: dict | None = Depends(session_user)):
        return json_response({"user_id": None if user is None else user.get("id")})

    style_router = domain_router(
        errors=ErrorStyle(shape="error"),
        auth=require_operator,
    )

    @style_router.post("/api/_r3/style-shape")
    async def style_shape(
        body: _Upload = json_body(
            _Upload, style=ErrorStyle(shape="detail", invalid_json_as_empty=True)
        ),
    ):
        return json_response({"filename": body.filename})

    nested_router = domain_router(
        errors=ErrorStyle(shape="ok_error"),
        auth=require_operator,
    )

    @nested_router.post("/api/_r3/nested")
    async def nested(body: _Nested = json_body(_Nested)):
        return json_response({"ok": True, "name": body.name, "x": body.inner.x})

    admin_router = domain_router(auth=require_admin)

    @admin_router.get("/api/_r3/admin")
    async def admin_probe(user: dict = Depends(require_admin)):
        return json_response({"id": user.get("id"), "role": user.get("role")})

    icp_router = domain_router(
        errors=ErrorStyle(shape="ok_error"),
        auth=require_operator,
    )

    @icp_router.post("/api/_r3/from-icp")
    async def from_icp(
        env: FakeEnv = Depends(get_env),
        body: _IcpImport = json_body(_IcpImport),
    ):
        if env.DEMO_LIMIT:
            raise ApiError(
                429, {"ok": False, "error": "demo_campaign_limit", "limit": 5}
            )
        if not body.industry:
            raise ApiError(400, {"ok": False, "error": "industry required"})
        return json_response({"ok": True, "icp_id": body.icp_id})

    app.include_router(query_router)
    app.include_router(scope_router)
    app.include_router(open_router)
    app.include_router(style_router)
    app.include_router(nested_router)
    app.include_router(admin_router)
    app.include_router(icp_router)
    _remount_catch_all()
    app.state.round3_mounted = True


_ensure_round3_routes()


async def _user_cookie(
    env: FakeEnv,
    *,
    user_id: str,
    role: str,
    token: str,
    expires_at: str = "",
) -> str:
    db = Database(env.DB)
    await UsersRepo(db).create(
        id=user_id,
        email=f"{user_id}@example.com",
        password_hash=await hash_password("x"),
        role=role,
        expires_at=expires_at,
    )
    await SessionsRepo(db).create(user_id=user_id, token=token, expires_at=new_expiry())
    return token


def _session_user_statements(engine) -> list[str]:
    seen: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):
        lowered = statement.lower()
        if "sessions" in lowered or "users" in lowered:
            seen.append(statement)

    return seen


@pytest.mark.asyncio
async def test_query_model_blank_value_uses_non_empty_default():
    env = FakeEnv()
    blank = await call(
        FakeRequest(url="/api/_r3/shift?range=", headers=_auth_headers(env)),
        env,
        "/api/_r3/shift",
        "GET",
    )
    assert blank.status == 200
    assert json.loads(blank.body) == {"range": "today"}

    missing = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_r3/shift",
        "GET",
    )
    assert json.loads(missing.body) == {"range": "today"}

    given = await call(
        FakeRequest(url="/api/_r3/shift?range=week", headers=_auth_headers(env)),
        env,
        "/api/_r3/shift",
        "GET",
    )
    assert json.loads(given.body) == {"range": "week"}


@pytest.mark.asyncio
async def test_operator_session_user_and_viewer_scope_resolve_session_once():
    env = FakeEnv()
    token = await _user_cookie(env, user_id="op1", role="operator", token="op-session")
    seen = _session_user_statements(env.DB.sqlalchemy_engine)
    response = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/_r3/scope",
        "GET",
    )
    assert response.status == 200
    assert json.loads(response.body) == {
        "user_id": "op1",
        "scope_user_id": "op1",
        "unrestricted": False,
    }
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_machine_token_demo_expiry_and_admin_only_unchanged():
    env = FakeEnv()
    machine = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_r3/scope",
        "GET",
    )
    assert machine.status == 200
    assert json.loads(machine.body) == {
        "user_id": None,
        "scope_user_id": None,
        "unrestricted": True,
    }

    scout = await call(
        FakeRequest(headers={"authorization": f"Bearer {env.SCOUT_API_TOKEN}"}),
        env,
        "/api/_r3/scope",
        "GET",
    )
    assert scout.status == 200
    assert json.loads(scout.body)["unrestricted"] is True

    super_token = await _user_cookie(
        env, user_id="su1", role="superadmin", token="su-session"
    )
    superadmin = await call(
        FakeRequest(headers={"cookie": f"session={super_token}"}),
        env,
        "/api/_r3/scope",
        "GET",
    )
    assert json.loads(superadmin.body) == {
        "user_id": "su1",
        "scope_user_id": "su1",
        "unrestricted": True,
    }

    demo_token = await _user_cookie(
        env,
        user_id="demo1",
        role="demo",
        token="demo-session",
        expires_at="2020-01-01T00:00:00+00:00",
    )
    expired = await call(
        FakeRequest(headers={"cookie": f"session={demo_token}"}),
        env,
        "/api/_r3/scope",
        "GET",
    )
    assert expired.status == 403
    assert json.loads(expired.body) == {"error": "demo_expired"}

    operator_token = await _user_cookie(
        env, user_id="op2", role="operator", token="op2-session"
    )
    operator_admin = await call(
        FakeRequest(headers={"cookie": f"session={operator_token}"}),
        env,
        "/api/_r3/admin",
        "GET",
    )
    assert operator_admin.status == 401
    assert json.loads(operator_admin.body) == {"error": "unauthorized"}

    machine_admin = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_r3/admin",
        "GET",
    )
    assert machine_admin.status == 401

    admin_token = await _user_cookie(
        env, user_id="ad1", role="admin", token="ad-session"
    )
    admin = await call(
        FakeRequest(headers={"cookie": f"session={admin_token}"}),
        env,
        "/api/_r3/admin",
        "GET",
    )
    assert admin.status == 200
    assert json.loads(admin.body) == {"id": "ad1", "role": "admin"}


@pytest.mark.asyncio
async def test_session_user_denies_without_router_auth():
    env = FakeEnv()
    denied = await call(FakeRequest(), env, "/api/_r3/session-open", "GET")
    assert denied.status == 401
    assert json.loads(denied.body) == {"error": "unauthorized"}

    machine = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_r3/session-open",
        "GET",
    )
    assert machine.status == 200
    assert json.loads(machine.body) == {"user_id": None}

    token = await _user_cookie(env, user_id="op3", role="operator", token="op3-session")
    session = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/_r3/session-open",
        "GET",
    )
    assert session.status == 200
    assert json.loads(session.body) == {"user_id": "op3"}


@pytest.mark.asyncio
async def test_json_body_style_override_shapes_validation_error():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{bad"),
        env,
        "/api/_r3/style-shape",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"detail": "invalid request"}


@pytest.mark.asyncio
async def test_bridge_skips_converted_module_that_still_has_handle(monkeypatch):
    import neocortex.llm.routes as llm_routes

    async def handle(request, env, path, method):
        if path == "/api/_r3/legacy-llm":
            return Response(
                '{"from": "legacy"}',
                status=200,
                headers={"content-type": "application/json"},
            )
        return None

    monkeypatch.setattr(llm_routes, "handle", handle, raising=False)
    response = await call(FakeRequest(), FakeEnv(), "/api/_r3/legacy-llm", "GET")
    assert response.status == 404
    assert json.loads(response.body) == {
        "error": "not found",
        "path": "/api/_r3/legacy-llm",
    }


@pytest.mark.asyncio
async def test_nested_json_body_openapi_refs_resolve():
    env = FakeEnv()
    token = await _user_cookie(env, user_id="admin1", role="admin", token="admin-session")
    spec = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/openapi.json",
        "GET",
    )
    assert spec.status == 200
    body = json.loads(spec.body)
    schema = body["paths"]["/api/_r3/nested"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    dumped = json.dumps(schema)
    assert "#/$defs/" not in dumped
    inner = schema["properties"]["inner"]
    ref = inner.get("$ref")
    if isinstance(ref, str):
        assert ref.startswith("#/components/schemas/")
        inner = body["components"]["schemas"][ref.rsplit("/", 1)[-1]]
    assert inner["properties"]["x"]["type"] == "integer"


@pytest.mark.asyncio
async def test_icp_style_checks_keep_state_before_later_body_fields():
    env = FakeEnv()
    missing_id = await call(
        FakeRequest(headers=_auth_headers(env), body='{"industry": ""}'),
        env,
        "/api/_r3/from-icp",
        "POST",
    )
    assert missing_id.status == 400
    assert json.loads(missing_id.body) == {"ok": False, "error": "icp_id required"}

    env.DEMO_LIMIT = True
    limited = await call(
        FakeRequest(
            headers=_auth_headers(env),
            body='{"icp_id": "icp1"}',
        ),
        env,
        "/api/_r3/from-icp",
        "POST",
    )
    assert limited.status == 429
    assert json.loads(limited.body)["error"] == "demo_campaign_limit"

    env.DEMO_LIMIT = False
    missing_industry = await call(
        FakeRequest(
            headers=_auth_headers(env),
            body='{"icp_id": "icp1"}',
        ),
        env,
        "/api/_r3/from-icp",
        "POST",
    )
    assert missing_industry.status == 400
    assert json.loads(missing_industry.body) == {
        "ok": False,
        "error": "industry required",
    }
