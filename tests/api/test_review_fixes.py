"""Regression checks for the review BLOCKER / FIX / NIT items."""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import json
import sqlite3
import sys
import types
from http.client import HTTPMessage
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
from pydantic import BaseModel, StrictStr, field_validator

from starlette.responses import Response

from neocortex.api.app import app
from neocortex.api.deps import require_agent, require_machine, require_operator
from neocortex.api.errors import ApiRoute, ErrorStyle, domain_router
from neocortex.api.responses import stream_response
from neocortex.auth.password import hash_password
from neocortex.db.session import Database
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.users import UsersRepo
import support
from support import call

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_api_review", _SUPPORT_PATH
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
    def __init__(self, *, voice: bool = False, scout: bool = False) -> None:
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
        form: dict | None = None,
    ) -> None:
        self.headers = headers or {}
        self._body = body
        self.url = url
        self._form = form

    async def json(self) -> Any:
        if isinstance(self._body, (bytes, bytearray)):
            return json.loads(self._body.decode("utf-8"))
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body

    async def text(self) -> str:
        if self._body is None:
            return ""
        if isinstance(self._body, (bytes, bytearray)):
            return bytes(self._body).decode("utf-8", "replace")
        if isinstance(self._body, str):
            return self._body
        return json.dumps(self._body)


class FakeEnv:
    def __init__(self, *, voice: bool = False, scout: bool = False) -> None:
        self.DB = FakeRawD1(voice=voice, scout=scout)
        self.AGENT_API_TOKEN = "test-agent-token"
        self.SCOUT_API_TOKEN = "test-scout-token"
        self.ENVIRONMENT = "test"
        self.ZADARMA_API_SECRET = "zad-secret"


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


def _sign(secret: str, result_raw: str) -> str:
    raw = hmac.new(secret.encode(), result_raw.encode(), hashlib.sha1).digest()
    return base64.b64encode(raw).decode()


def _remount_catch_all() -> None:
    catch_alls = [
        route
        for route in app.router.routes
        if getattr(route, "path", "") == "/{full_path:path}"
    ]
    for route in catch_alls:
        app.router.routes.remove(route)
        app.router.routes.append(route)


class _ProbeBody(BaseModel):
    name: StrictStr


class _ValidatedBody(BaseModel):
    n: StrictStr

    @field_validator("n")
    @classmethod
    def _check(cls, value: str) -> str:
        if value == "bad":
            raise ValueError("n is bad")
        if value == "assert":
            raise AssertionError("n asserted")
        return value


class _Chunk:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def to_bytes(self) -> bytes:
        return self._data


class _Stream:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._done = False

    def __aiter__(self) -> "_Stream":
        return self

    async def __anext__(self) -> _Chunk:
        if self._done:
            raise StopAsyncIteration
        self._done = True
        return _Chunk(self._data)


class NativeResponse:
    """workers.Response shape: `.body` is a stream, never str/bytes."""

    def __init__(
        self,
        data: bytes,
        status: int = 200,
        headers: list[tuple[str, str]] | None = None,
    ) -> None:
        self._data = data
        self.status = status
        self.headers = HTTPMessage()
        for key, value in headers or []:
            self.headers.add_header(key, value)
        self.body = _Stream(data)
        self.used: list[str] = []

    async def text(self) -> str:
        self.used.append("text")
        return self._data.decode("utf-8", "replace")

    async def bytes(self) -> bytes:
        self.used.append("bytes")
        return self._data


def _ensure_review_routes() -> None:
    if getattr(app.state, "review_routes_mounted", False):
        return

    probe = domain_router(
        errors=ErrorStyle(shape="ok_error"),
        auth=require_operator,
    )

    @probe.post("/api/_probe/echo")
    async def probe_echo(body: _ProbeBody) -> dict:
        return {"ok": True, "name": body.name}

    empty_ok = domain_router(
        errors=ErrorStyle(shape="ok_error", invalid_json_as_empty=True),
        auth=require_operator,
    )

    @empty_ok.post("/api/_probe/empty-ok")
    async def probe_empty_ok(body: _ProbeBody) -> dict:
        return {"ok": True, "name": body.name}

    non_object = domain_router(
        errors=ErrorStyle(shape="detail", non_object="invalid"),
        auth=require_operator,
    )

    @non_object.post("/api/_probe/non-object")
    async def probe_non_object(body: _ProbeBody) -> dict:
        return {"ok": True, "name": body.name}

    validated = domain_router(
        errors=ErrorStyle(shape="error"),
        auth=require_operator,
    )

    @validated.post("/api/_probe/validated")
    async def probe_validated(body: _ValidatedBody) -> dict:
        return {"ok": True, "n": body.n}

    def _mapper(request, exc):
        return 422, {"custom": True, "path": request.url.path}

    mapped = domain_router(
        errors=ErrorStyle(shape="error", validation_mapper=_mapper),
        auth=require_operator,
    )

    @mapped.post("/api/_probe/mapped")
    async def probe_mapped(body: _ProbeBody) -> dict:
        return {"ok": True, "name": body.name}

    machine = domain_router(
        errors=ErrorStyle(shape="detail"),
        auth=require_machine,
    )

    @machine.post("/api/_probe/machine")
    async def probe_machine() -> dict:
        return {"ok": True}

    agent = domain_router(
        errors=ErrorStyle(shape="detail"),
        auth=require_agent,
    )

    @agent.get("/api/_probe/agent")
    async def probe_agent() -> dict:
        return {"ok": True}

    recording = NativeResponse(
        b"OggS\x00\x02\xff\xfe\x80\x81audio",
        headers=[
            ("content-type", "audio/ogg"),
            ("Set-Cookie", "a=1"),
            ("Set-Cookie", "b=2"),
        ],
    )
    native_json = NativeResponse(
        b'{"ok": true}',
        headers=[("content-type", "application/json")],
    )
    app.state.review_recording = recording
    app.state.review_native_json = native_json

    cleanup = domain_router()

    @cleanup.get("/api/_legacy/recordings-probe")
    async def recordings_probe() -> Response:
        rec = app.state.review_recording
        return stream_response(
            rec.body,
            headers=[
                ("content-type", "audio/ogg"),
                ("Set-Cookie", "a=1"),
                ("Set-Cookie", "b=2"),
            ],
        )

    @cleanup.get("/api/native-json")
    async def native_json_probe() -> Response:
        native = app.state.review_native_json
        data = await native.bytes()
        return Response(content=data, media_type="application/json")

    @cleanup.get("/api/boom")
    async def boom_probe() -> None:
        raise RuntimeError("kaboom")

    app.include_router(probe)
    app.include_router(empty_ok)
    app.include_router(non_object)
    app.include_router(validated)
    app.include_router(mapped)
    app.include_router(machine)
    app.include_router(agent)
    app.include_router(cleanup)
    _remount_catch_all()
    app.state.review_routes_mounted = True


_ensure_review_routes()


@pytest.mark.asyncio
async def test_signed_urlencoded_zadarma_sms_is_stored():
    env = FakeEnv(voice=True)
    result_raw = json.dumps(
        {
            "event": "SMS",
            "caller_id": "5551234567",
            "caller_did": "8005551212",
            "text": "hello form",
        }
    )
    form = {
        "event": "SMS",
        "result": result_raw,
        "caller_id": "5551234567",
        "caller_did": "8005551212",
        "text": "hello form",
    }
    response = await call(
        FakeRequest(
            headers={
                "content-type": "application/x-www-form-urlencoded",
                "Signature": _sign(env.ZADARMA_API_SECRET, result_raw),
            },
            body=urlencode(form),
        ),
        env,
        "/webhooks/zadarma",
        "POST",
    )
    assert response.status == 200
    body = json.loads(response.body)
    assert body["ok"] is True
    assert body["inserted"] is True
    rows = await InboundTextsRepo(Database(env.DB)).list()
    assert len(rows) == 1
    assert rows[0]["body"] == "hello form"


@pytest.mark.asyncio
async def test_signed_multipart_zadarma_sms_is_stored():
    env = FakeEnv(voice=True)
    result_raw = json.dumps(
        {
            "event": "SMS",
            "caller_id": "5551234567",
            "caller_did": "8005551212",
            "text": "hello multipart",
        }
    )
    boundary = "----zadarma"
    parts = {
        "event": "SMS",
        "result": result_raw,
        "caller_id": "5551234567",
        "caller_did": "8005551212",
        "text": "hello multipart",
    }
    chunks = []
    for name, value in parts.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"
        )
    raw = ("".join(chunks) + f"--{boundary}--\r\n").encode("utf-8")
    response = await call(
        FakeRequest(
            headers={
                "content-type": f"multipart/form-data; boundary={boundary}",
                "Signature": _sign(env.ZADARMA_API_SECRET, result_raw),
            },
            body=raw,
        ),
        env,
        "/webhooks/zadarma",
        "POST",
    )
    assert response.status == 200
    assert json.loads(response.body)["inserted"] is True


@pytest.mark.asyncio
async def test_form_zadarma_bad_signature_is_401():
    env = FakeEnv(voice=True)
    response = await call(
        FakeRequest(
            headers={
                "content-type": "application/x-www-form-urlencoded",
                "Signature": "bad",
            },
            body=urlencode({"event": "SMS", "result": "{}"}),
        ),
        env,
        "/webhooks/zadarma",
        "POST",
    )
    assert response.status == 401
    assert json.loads(response.body) == {"detail": "unauthorized"}


@pytest.mark.asyncio
async def test_form_get_returns_first_duplicate():
    env = FakeEnv(voice=True)
    first = '{"event":"SMS"}'
    body = urlencode([("result", first), ("result", "second"), ("event", "SMS")])
    response = await call(
        FakeRequest(
            headers={
                "content-type": "application/x-www-form-urlencoded",
                "Signature": _sign(env.ZADARMA_API_SECRET, first),
            },
            body=body,
        ),
        env,
        "/webhooks/zadarma",
        "POST",
    )
    # Duplicate field names are rejected even when the signature matches the first `result`.
    assert response.status == 401
    assert json.loads(response.body) == {"detail": "unauthorized"}


@pytest.mark.asyncio
async def test_recording_stream_bytes_are_not_decoded():
    payload = b"OggS\x00\x02\xff\xfe\x80\x81audio"
    native = app.state.review_recording
    env = FakeEnv()
    response = await call(FakeRequest(), env, "/api/_legacy/recordings-probe", "GET")
    assert response.status == 200
    assert response.raw_body == payload
    assert "text" not in native.used
    cookies = [value for key, value in response.header_list if key == "set-cookie"]
    assert cookies == ["a=1", "b=2"]


@pytest.mark.asyncio
async def test_native_json_response_uses_bytes_not_text():
    native = app.state.review_native_json
    response = await call(FakeRequest(), FakeEnv(), "/api/native-json", "GET")
    assert response.raw_body == b'{"ok": true}'
    assert native.used == ["bytes"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"content-type": "text/plain"},
        {"content-type": "application/x-www-form-urlencoded"},
    ],
)
async def test_json_body_parsed_without_json_content_type(headers):
    env = FakeEnv()
    merged = {**_auth_headers(env), **headers}
    response = await call(
        FakeRequest(headers=merged, body='{"name":"x"}'),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 200
    assert json.loads(response.body) == {"ok": True, "name": "x"}


@pytest.mark.asyncio
async def test_empty_json_body_is_invalid_json():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body=""),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid json body"}


@pytest.mark.asyncio
async def test_invalid_json_body_is_invalid_json():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{not-json"),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid json body"}


@pytest.mark.asyncio
async def test_null_json_body_is_treated_as_empty_object():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="null"),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid request"}


@pytest.mark.asyncio
async def test_invalid_utf8_json_body_is_replaced_and_parsed():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body=b'{"name":"\xff"}'),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 200
    assert json.loads(response.body)["name"] == "\ufffd"


@pytest.mark.asyncio
async def test_invalid_json_as_empty_style():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{bad"),
        env,
        "/api/_probe/empty-ok",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid request"}


@pytest.mark.asyncio
async def test_non_object_invalid_style():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="null"),
        env,
        "/api/_probe/non-object",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"detail": "invalid json body"}


@pytest.mark.asyncio
async def test_login_accepts_bom_and_invalid_utf8():
    env = FakeEnv()
    await UsersRepo(Database(env.DB)).create(
        id="u1",
        email="a@x.com",
        password_hash=await hash_password("secret"),
        role="operator",
    )
    bom = await call(
        FakeRequest(body='\ufeff{"email":"a@x.com","password":"secret"}'),
        env,
        "/api/auth/login",
        "POST",
    )
    assert bom.status == 200
    bad = await call(
        FakeRequest(body=b'{"email":"a@x.com","password":"secret\xff"}'),
        env,
        "/api/auth/login",
        "POST",
    )
    # Replacement keeps JSON parseable; credentials then fail instead of "invalid json body".
    assert bad.status == 401
    assert json.loads(bad.body)["error"] == "invalid credentials"


@pytest.mark.asyncio
async def test_json_responses_are_one_body_message():
    env = FakeEnv()
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/health",
        "raw_path": b"/api/health",
        "query_string": b"",
        "headers": [],
        "client": ("testclient", 50000),
        "server": ("test", 80),
        "env": env,
    }
    await app(scope, receive, send)
    bodies = [m for m in messages if m["type"] == "http.response.body"]
    assert len(bodies) == 1
    assert bodies[0].get("more_body") in (False, None)


@pytest.mark.asyncio
async def test_oauth2_redirect_is_not_public():
    response = await call(FakeRequest(), FakeEnv(), "/docs/oauth2-redirect", "GET")
    assert response.status == 404
    assert json.loads(response.body) == {
        "error": "not found",
        "path": "/docs/oauth2-redirect",
    }


@pytest.mark.asyncio
async def test_encoded_paths_stay_raw():
    env = FakeEnv()
    job = await call(
        FakeRequest(headers=_auth_headers(env)), env, "/api/jobs/a%2Fb", "GET"
    )
    assert job.status == 404
    assert json.loads(job.body) == {"ok": False, "error": "not found"}

    budget = await call(
        FakeRequest(headers=_auth_headers(env)), env, "/api/llm%2Fbudget", "GET"
    )
    assert budget.status == 404
    assert json.loads(budget.body) == {
        "error": "not found",
        "path": "/api/llm%2Fbudget",
    }

    spaced = await call(FakeRequest(), env, "/api/foo%20bar", "GET")
    assert spaced.status == 404
    assert json.loads(spaced.body) == {
        "error": "not found",
        "path": "/api/foo%20bar",
    }


@pytest.mark.asyncio
async def test_require_machine_uses_router_error_shape():
    response = await call(FakeRequest(), FakeEnv(), "/api/_probe/machine", "POST")
    assert response.status == 401
    assert json.loads(response.body) == {"detail": "unauthorized"}


@pytest.mark.asyncio
async def test_require_agent_rejects_scout_token_and_accepts_agent_token():
    env = FakeEnv()
    scout = await call(
        FakeRequest(headers={"authorization": f"Bearer {env.SCOUT_API_TOKEN}"}),
        env,
        "/api/_probe/agent",
        "GET",
    )
    assert scout.status == 401
    assert json.loads(scout.body) == {"detail": "unauthorized"}

    agent = await call(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/_probe/agent",
        "GET",
    )
    assert agent.status == 200
    assert json.loads(agent.body) == {"ok": True}


@pytest.mark.asyncio
async def test_value_error_message_strips_pydantic_prefix():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body='{"n":"bad"}'),
        env,
        "/api/_probe/validated",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"error": "n is bad"}


@pytest.mark.asyncio
async def test_assertion_error_message_uses_original_text():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body='{"n":"assert"}'),
        env,
        "/api/_probe/validated",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"error": "n asserted"}


@pytest.mark.asyncio
async def test_validation_mapper_can_return_full_body():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{}"),
        env,
        "/api/_probe/mapped",
        "POST",
    )
    assert response.status == 422
    assert json.loads(response.body) == {
        "custom": True,
        "path": "/api/_probe/mapped",
    }


@pytest.mark.asyncio
async def test_unmapped_validation_does_not_leak_pydantic_text():
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env), body="{}"),
        env,
        "/api/_probe/echo",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": "invalid request"}
    assert "Field required" not in response.body


@pytest.mark.asyncio
async def test_adapter_does_not_invent_content_type(monkeypatch):
    seen: dict[str, Any] = {}

    async def fake_app(scope, receive, send):
        seen["headers"] = list(scope["headers"])
        seen["path"] = scope["path"]
        seen["raw_path"] = scope["raw_path"]
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    monkeypatch.setattr(support, "app", fake_app)
    await call(FakeRequest(body={"a": 1}), FakeEnv(), "/api/jobs/a%2Fb", "POST")
    assert not any(key == b"content-type" for key, _ in seen["headers"])
    assert seen["path"] == "/api/jobs/a/b"
    assert seen["raw_path"] == b"/api/jobs/a%2Fb"


@pytest.mark.asyncio
async def test_adapter_sends_form_and_keeps_duplicate_response_headers(monkeypatch):
    seen: dict[str, Any] = {}

    async def fake_app(scope, receive, send):
        message = await receive()
        seen["body"] = message["body"]
        seen["headers"] = list(scope["headers"])
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"set-cookie", b"a=1"), (b"set-cookie", b"b=2")],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})

    monkeypatch.setattr(support, "app", fake_app)
    response = await call(
        FakeRequest(form={"event": "SMS", "result": "{}"}),
        FakeEnv(),
        "/webhooks/zadarma",
        "POST",
    )
    assert b"event=SMS" in seen["body"]
    assert (b"content-type", b"application/x-www-form-urlencoded") in seen["headers"]
    assert [v for k, v in response.header_list if k == "set-cookie"] == ["a=1", "b=2"]
    assert response.headers.get("Set-Cookie") == "b=2"


@pytest.mark.asyncio
async def test_adapter_json_raise_is_not_silently_empty(monkeypatch):
    class Raising:
        headers = {}

        async def json(self):
            raise ValueError("bad json")

        async def text(self):
            return "{not-json"

    seen: dict[str, Any] = {}

    async def fake_app(scope, receive, send):
        message = await receive()
        seen["body"] = message["body"]
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    monkeypatch.setattr(support, "app", fake_app)
    await call(Raising(), FakeEnv(), "/api/_probe/echo", "POST")
    assert seen["body"] == b"{not-json"


@pytest.mark.asyncio
async def test_legacy_uncaught_error_logs_dispatch(capsys):
    with pytest.raises(RuntimeError, match="kaboom"):
        await call(FakeRequest(), FakeEnv(), "/api/boom", "GET")
    err = capsys.readouterr().err
    events = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    failed = [e for e in events if e.get("event") == "request_failed"]
    assert failed
    assert failed[-1]["handler"] == "test_review_fixes"


@pytest.mark.asyncio
async def test_llm_budget_json_keeps_nan(monkeypatch):
    async def usage_today_for(db, providers):
        return {provider: {"spent": float("nan")} for provider in providers}

    monkeypatch.setattr("neocortex.llm.routes.budget.usage_today_for", usage_today_for)
    env = FakeEnv()
    response = await call(
        FakeRequest(headers=_auth_headers(env)), env, "/api/llm/budget", "GET"
    )
    assert response.status == 200
    assert "NaN" in response.body


@pytest.mark.asyncio
async def test_insights_duplicate_campaign_id_uses_first():
    env = FakeEnv(scout=True)
    now = "2026-10-18T00:00:00+00:00"
    env.DB._conn.execute(
        "INSERT INTO campaigns (id, name, industry, created_at, updated_at) "
        "VALUES ('camp_1', 'Plumbers', 'plumbing', ?, ?)",
        (now, now),
    )
    env.DB._conn.commit()
    response = await call(
        FakeRequest(
            url="/api/insights/funnel?campaignId=camp_1&campaignId=missing",
            headers=_auth_headers(env),
        ),
        env,
        "/api/insights/funnel",
        "GET",
    )
    assert response.status == 200
    assert json.loads(response.body)["campaignId"] == "camp_1"


def test_domain_router_rejects_route_class():
    with pytest.raises(TypeError):
        domain_router(route_class=ApiRoute)


def _install_entry_fakes(monkeypatch):
    workers = sys.modules.get("workers")
    if workers is None:
        workers = types.ModuleType("workers")
        sys.modules["workers"] = workers

    class _Resp:
        def __init__(self, body="", status=200, headers=None):
            self.body = body
            self.status = status
            self.headers = headers or {}

    class _Entrypoint:
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(workers, "Response", getattr(workers, "Response", _Resp), raising=False)
    monkeypatch.setattr(workers, "WorkerEntrypoint", _Entrypoint, raising=False)
    monkeypatch.setattr(workers, "WorkflowEntrypoint", _Entrypoint, raising=False)

    calls: dict[str, Any] = {"asgi": [], "assets": []}

    class _Asgi:
        @staticmethod
        async def fetch(app, request, env, ctx):
            calls["asgi"].append(request)
            path = request.url.split("?", 1)[0]
            if path.endswith("/webhooks/zadarma"):
                return _Resp(body='{"ok": true}', status=200, headers={})
            if "/webhooks/" in path:
                return _Resp(
                    body='{"error": "not found"}',
                    status=404,
                    headers={"x-neocortex-unmatched": "1"},
                )
            return _Resp(body='{"ok": true}', status=200, headers={})

    monkeypatch.setattr(workers, "asgi", _Asgi, raising=False)
    return calls


@pytest.mark.asyncio
async def test_entry_clones_webhooks_and_imports_asgi_at_top(monkeypatch):
    calls = _install_entry_fakes(monkeypatch)
    spec = importlib.util.spec_from_file_location(
        "entry_review", _ROOT / "src/entry.py"
    )
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    assert entry.asgi is sys.modules["workers"].asgi

    class _Req:
        def __init__(self, url: str, method: str = "GET") -> None:
            self.url = url
            self.method = method
            self._clone = None

        def clone(self):
            cloned = _Req(self.url, self.method)
            self._clone = cloned
            return cloned

    class _Assets:
        async def fetch(self, request):
            calls["assets"].append(request)
            return sys.modules["workers"].Response(body="asset", status=200, headers={})

    env = types.SimpleNamespace(ASSETS=_Assets())
    worker = entry.Default()
    worker.env = env
    worker.ctx = None

    matched = _Req("https://worker.test/webhooks/zadarma", "POST")
    await worker.fetch(matched)
    assert calls["asgi"][-1] is matched._clone
    assert calls["assets"] == []

    unmatched = _Req("https://worker.test/webhooks/nope", "POST")
    await worker.fetch(unmatched)
    assert calls["asgi"][-1] is unmatched._clone
    assert calls["assets"][-1] is unmatched

    api = _Req("https://worker.test/api/health", "GET")
    await worker.fetch(api)
    assert calls["asgi"][-1] is api

    asset = _Req("https://worker.test/index.html", "GET")
    await worker.fetch(asset)
    assert calls["assets"][-1] is asset
    assert all(req is not asset for req in calls["asgi"])
