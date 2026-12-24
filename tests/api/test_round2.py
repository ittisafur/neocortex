"""Round 2 review: adapter headers, conversion helpers, logging, entry import."""

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends
from pydantic import BaseModel, StrictStr

from neocortex.api.app import app
from neocortex.api.deps import json_body, query_int, query_model, require_operator, session_user
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.legacy import _legacy_handlers
from neocortex.api.registry import ROUTE_MODULES
from neocortex.api.responses import json_response, stream_response
from neocortex.auth.password import hash_password
from neocortex.auth.sessions import new_expiry
from neocortex.db.d1 import D1
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from support import call

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_api_round2", _SUPPORT_PATH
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


class GetHeaders:
    """Workers-style headers: `.get` only, no `.items`."""

    def __init__(self, data: dict[str, str] | None = None) -> None:
        self._data = {k.lower(): v for k, v in (data or {}).items()}

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key.lower(), default)


class FakeRequest:
    def __init__(
        self,
        *,
        headers: Any = None,
        body: Any = None,
        url: str = "",
    ) -> None:
        self.headers = headers if headers is not None else {}
        self._body = body
        self.url = url


class FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1()
        self.AGENT_API_TOKEN = "test-agent-token"
        self.ENVIRONMENT = "test"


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


class _Page(BaseModel):
    page: query_int(1) = 1
    limit: query_int(20) = 20
    phone: str = ""


def _ensure_round2_routes() -> None:
    if getattr(app.state, "round2_mounted", False):
        return

    router = domain_router(
        errors=ErrorStyle(shape="ok_error"),
        auth=require_operator,
    )

    async def load_item(item_id: str) -> str:
        if item_id != "ok":
            raise ApiError(404, {"ok": False, "error": "not found"})
        return item_id

    @router.post("/api/_r2/{item_id}/upload")
    async def upload(
        item: str = Depends(load_item),
        body: _Upload = json_body(_Upload),
    ):
        return json_response({"ok": True, "filename": body.filename, "item": item})

    @router.post("/api/_r2/empty-ok")
    async def empty_ok(
        body: _Upload = json_body(
            _Upload, style=ErrorStyle(shape="ok_error", invalid_json_as_empty=True)
        ),
    ):
        return json_response({"ok": True, "filename": body.filename})

    @router.get("/api/_r2/query")
    async def query_page(page: _Page = query_model(_Page)):
        return json_response(page.model_dump())

    session_router = domain_router(auth=require_operator)

    @session_router.get("/api/_r2/session")
    async def session_probe(user: dict | None = Depends(session_user)):
        return json_response({"user_id": None if user is None else user.get("id")})

    stream_router = domain_router()

    @stream_router.get("/api/_r2/stream")
    async def stream_probe():
        async def chunks():
            yield b"OggS\xff\xfe"

        return stream_response(chunks(), headers={"content-type": "audio/ogg"})

    app.include_router(router)
    app.include_router(session_router)
    app.include_router(stream_router)
    _remount_catch_all()
    app.state.round2_mounted = True


_ensure_round2_routes()


async def _admin_cookie(env: FakeEnv) -> str:
    db = D1(env.DB)
    await UsersRepo(db).create(
        id="admin1",
        email="admin@example.com",
        password_hash=await hash_password("x"),
        role="admin",
    )
    token = "admin-session-token"
    await SessionsRepo(db).create(
        user_id="admin1", token=token, expires_at=new_expiry()
    )
    return token


@pytest.mark.asyncio
async def test_adapter_reads_get_only_headers():
    env = FakeEnv()
    denied = await call(
        FakeRequest(headers=GetHeaders()),
        env,
        "/api/llm/budget",
        "GET",
    )
    assert denied.status == 401

    allowed = await call(
        FakeRequest(headers=GetHeaders(_auth_headers(env))),
        env,
        "/api/llm/budget",
        "GET",
    )
    assert allowed.status == 200
    assert json.loads(allowed.body)["ok"] is True


@pytest.mark.asyncio
async def test_adapter_headers_without_get_or_items_raise():
    class Opaque:
        pass

    with pytest.raises(TypeError):
        await call(
            FakeRequest(headers=Opaque()),
            FakeEnv(),
            "/api/health",
            "GET",
        )


@pytest.mark.asyncio
async def test_json_body_runs_after_path_check():
    env = FakeEnv()
    missing = await call(
        FakeRequest(headers=_auth_headers(env), body="{bad"),
        env,
        "/api/_r2/gone/upload",
        "POST",
    )
    assert missing.status == 404
    assert json.loads(missing.body) == {"ok": False, "error": "not found"}

    bad = await call(
        FakeRequest(headers=_auth_headers(env), body="{bad"),
        env,
        "/api/_r2/ok/upload",
        "POST",
    )
    assert bad.status == 400
    assert json.loads(bad.body) == {"ok": False, "error": "invalid json body"}

    ok = await call(
        FakeRequest(
            headers=_auth_headers(env),
            body='{"filename":"a.txt","content_base64":"YQ=="}',
        ),
        env,
        "/api/_r2/ok/upload",
        "POST",
    )
    assert ok.status == 200
    assert json.loads(ok.body)["filename"] == "a.txt"


@pytest.mark.asyncio
async def test_json_body_style_override_treats_bad_json_as_empty():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{bad"),
        env,
        "/api/_r2/empty-ok",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid request"}


@pytest.mark.asyncio
async def test_json_body_model_appears_in_openapi():
    env = FakeEnv()
    token = await _admin_cookie(env)
    spec = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/openapi.json",
        "GET",
    )
    assert spec.status == 200
    body = json.loads(spec.body)
    schema = body["paths"]["/api/_r2/{item_id}/upload"]["post"]["requestBody"]
    dumped = json.dumps(schema)
    assert "filename" in dumped
    assert "content_base64" in dumped


@pytest.mark.asyncio
async def test_query_model_first_non_blank_and_bad_int_default():
    env = FakeEnv()
    bad_int = await call(
        FakeRequest(
            url="/api/_r2/query?page=abc&limit=",
            headers=_auth_headers(env),
        ),
        env,
        "/api/_r2/query",
        "GET",
    )
    assert json.loads(bad_int.body) == {"page": 1, "limit": 20, "phone": ""}

    dup = await call(
        FakeRequest(
            url="/api/_r2/query?page=2&page=9&limit=5&phone=%2B1",
            headers=_auth_headers(env),
        ),
        env,
        "/api/_r2/query",
        "GET",
    )
    assert json.loads(dup.body) == {"page": 2, "limit": 5, "phone": "+1"}

    blank_then_value = await call(
        FakeRequest(
            url="/api/_r2/query?phone=&phone=x",
            headers=_auth_headers(env),
        ),
        env,
        "/api/_r2/query",
        "GET",
    )
    assert json.loads(blank_then_value.body)["phone"] == "x"


@pytest.mark.asyncio
async def test_session_user_machine_token_is_none_session_is_user():
    env = FakeEnv()
    machine = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_r2/session",
        "GET",
    )
    assert machine.status == 200
    assert json.loads(machine.body) == {"user_id": None}

    db = D1(env.DB)
    await UsersRepo(db).create(
        id="op1",
        email="op@example.com",
        password_hash=await hash_password("x"),
        role="operator",
    )
    token = "op-session"
    await SessionsRepo(db).create(
        user_id="op1", token=token, expires_at=new_expiry()
    )
    session = await call(
        FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/_r2/session",
        "GET",
    )
    assert session.status == 200
    assert json.loads(session.body) == {"user_id": "op1"}

    unauth = await call(FakeRequest(), env, "/api/_r2/session", "GET")
    assert unauth.status == 401


def test_route_modules_register_routers_and_keep_icp_before_scout():
    assert ROUTE_MODULES.index("neocortex.scout.icp_routes") < ROUTE_MODULES.index(
        "neocortex.scout.routes"
    )
    handler_modules = [
        getattr(handle, "__module__", "") for handle in _legacy_handlers()
    ]
    assert "neocortex.llm.routes" not in handler_modules
    assert "neocortex.jobs.routes" not in handler_modules
    assert "neocortex.scout.insights_routes" not in handler_modules
    assert "neocortex.auth.routes" in handler_modules
    assert handler_modules.index("neocortex.scout.icp_routes") < handler_modules.index(
        "neocortex.scout.routes"
    )


@pytest.mark.asyncio
async def test_stream_response_helper_keeps_binary_bytes():
    response = await call(FakeRequest(), FakeEnv(), "/api/_r2/stream", "GET")
    assert response.status == 200
    assert response.raw_body == b"OggS\xff\xfe"
    assert response.headers.get("content-type") == "audio/ogg"


@pytest.mark.asyncio
async def test_pydantic_route_accepts_bom_body():
    env = FakeEnv()
    response = await call(
        FakeRequest(
            headers=_auth_headers(env),
            body='\ufeff{"filename":"a.txt","content_base64":"YQ=="}',
        ),
        env,
        "/api/_r2/ok/upload",
        "POST",
    )
    assert response.status == 200
    assert json.loads(response.body)["filename"] == "a.txt"


@pytest.mark.asyncio
async def test_request_logged_exactly_once(capsys):
    response = await call(FakeRequest(), FakeEnv(), "/api/health", "GET")
    assert response.status == 200
    events = []
    for line in capsys.readouterr().out.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    request_events = [e for e in events if e.get("event") == "request"]
    assert len(request_events) == 1


@pytest.mark.asyncio
async def test_request_failed_logged_exactly_once(monkeypatch, capsys):
    async def boom(request, env, path, method):
        if path == "/api/boom-once":
            raise RuntimeError("kaboom")
        return None

    monkeypatch.setattr("neocortex.api.legacy._legacy_handlers", lambda: (boom,))
    with pytest.raises(RuntimeError, match="kaboom"):
        await call(FakeRequest(), FakeEnv(), "/api/boom-once", "GET")
    events = []
    captured = capsys.readouterr()
    for line in (captured.out + captured.err).splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    failed = [e for e in events if e.get("event") == "request_failed"]
    assert len(failed) == 1


@pytest.mark.asyncio
async def test_write_error_after_response_start_is_not_request_failed(capsys):
    env = FakeEnv()
    started = {"value": False}
    sent_body = {"value": False}

    async def receive() -> dict[str, Any]:
        if not sent_body["value"]:
            sent_body["value"] = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            started["value"] = True
            return
        if message["type"] == "http.response.body" and started["value"]:
            raise RuntimeError("client stopped reading")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/_r2/stream",
        "raw_path": b"/api/_r2/stream",
        "query_string": b"",
        "headers": [],
        "client": ("testclient", 50000),
        "server": ("test", 80),
        "env": env,
    }
    with pytest.raises(RuntimeError, match="client stopped reading"):
        await app(scope, receive, send)
    events = []
    captured = capsys.readouterr()
    for line in (captured.out + captured.err).splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    assert not [e for e in events if e.get("event") == "request_failed"]


@pytest.mark.asyncio
async def test_buffered_native_response_does_not_duplicate_content_length(monkeypatch):
    class Native:
        status = 200
        headers = {
            "content-type": "application/json",
            "content-length": "12",
        }
        body = '{"ok": true}'

    async def handle(request, env, path, method):
        if path == "/api/native-len":
            return Native()
        return None

    monkeypatch.setattr("neocortex.api.legacy._legacy_handlers", lambda: (handle,))
    response = await call(FakeRequest(), FakeEnv(), "/api/native-len", "GET")
    lengths = [v for k, v in response.header_list if k == "content-length"]
    assert len(lengths) == 1
