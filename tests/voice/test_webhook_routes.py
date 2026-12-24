"""Dispatch tests for `neocortex.voice.webhook_routes.handle`."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import sys
import types
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        _fw = types.ModuleType("workers")

        class _FakeResponse:
            def __init__(
                self, body: str = "", status: int = 200, headers: dict | None = None
            ) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        async def _noop_fetch(url: str, **kwargs: Any) -> Any:
            raise RuntimeError("fetch not mocked")

        _fw.Response = _FakeResponse
        _fw.fetch = _noop_fetch
        sys.modules["workers"] = _fw

if not hasattr(sys.modules["workers"], "Response"):

    class _FakeResponse2:
        def __init__(
            self, body: str = "", status: int = 200, headers: dict | None = None
        ) -> None:
            self.body = body
            self.status = status
            self.headers = headers or {}

    sys.modules["workers"].Response = _FakeResponse2

if not hasattr(sys.modules["workers"], "fetch"):

    async def _noop_fetch2(url: str, **kwargs: Any) -> Any:
        raise RuntimeError("fetch not mocked")

    sys.modules["workers"].fetch = _noop_fetch2

from neocortex.auth.password import hash_password
from neocortex.auth.sessions import new_expiry
from neocortex.db.d1 import D1
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.voice import webhook_routes as routes_mod
from neocortex.voice.webhook_routes import handle

_MIGRATIONS = (
    _ROOT / "infra" / "migrations" / "0001_init.sql",
    _ROOT / "infra" / "migrations" / "0005_voice.sql",
)
_RBAC_USERS_SQL = "ALTER TABLE users ADD COLUMN expires_at TEXT NOT NULL DEFAULT '';"


def _new_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for path in _MIGRATIONS:
        conn.executescript(path.read_text())
    conn.executescript(_RBAC_USERS_SQL)
    conn.commit()
    return conn


class _Stmt:
    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_Stmt":
        self._params = params
        return self

    async def run(self) -> Any:
        cur = self._conn.execute(self._sql, self._params)
        self._conn.commit()

        class R:
            success = True
            results = (
                [dict(row) for row in cur.fetchall()]
                if self._sql.strip().upper().startswith("SELECT")
                else []
            )
            meta = {"changes": cur.rowcount, "last_row_id": cur.lastrowid}

        return R()

    async def first(self) -> dict | None:
        cur = self._conn.execute(self._sql, self._params)
        row = cur.fetchone()
        return dict(row) if row else None


class FakeRawD1Binding:
    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or _new_conn()
        import importlib.util

        support_path = _ROOT / "tests" / "db" / "db_support.py"
        spec = importlib.util.spec_from_file_location("neocortex_test_db_support_webhook", support_path)
        support = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(support)
        self.sqlalchemy_engine = support.engine_from_connection(self._conn)

    def prepare(self, sql: str) -> _Stmt:
        return _Stmt(self._conn, sql)


class _Headers:
    def __init__(self, data: dict[str, str] | None = None) -> None:
        self._data = {k.lower(): v for k, v in (data or {}).items()}

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key.lower(), default)


class _FakeRequest:
    def __init__(
        self,
        *,
        url: str = "https://worker.test/webhooks/zadarma",
        method: str = "POST",
        headers: dict[str, str] | None = None,
        body: Any = None,
        form: dict[str, str] | None = None,
    ) -> None:
        self.url = url
        self.method = method
        self.headers = _Headers(headers)
        self._body = body
        self._form = form

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)

    async def form_data(self) -> dict[str, str]:
        return dict(self._form or {})


class _Env:
    def __init__(self, conn: sqlite3.Connection | None = None, **kwargs: Any) -> None:
        self.DB = FakeRawD1Binding(conn)
        for k, v in kwargs.items():
            setattr(self, k, v)


def _sign(secret: str, result_raw: str) -> str:
    raw = hmac.new(secret.encode(), result_raw.encode(), hashlib.sha1).digest()
    return base64.b64encode(raw).decode()


def _body(resp: Any) -> dict:
    raw = resp.body
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode()
    return json.loads(raw)


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_paths():
    assert await handle(_FakeRequest(), _Env(), "/api/other", "GET") is None
    assert await handle(_FakeRequest(), _Env(), "/webhooks/zadarma", "PUT") is None


@pytest.mark.asyncio
async def test_zadarma_echo_challenge():
    req = _FakeRequest(
        url="https://worker.test/webhooks/zadarma?zd_echo=ping123",
        method="GET",
    )
    resp = await handle(req, _Env(), "/webhooks/zadarma", "GET")
    assert resp is not None
    assert resp.body == "ping123"
    assert "text/plain" in resp.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_zadarma_rejects_bad_signature():
    env = _Env(ZADARMA_API_SECRET="secret")
    req = _FakeRequest(
        headers={"content-type": "application/json", "Signature": "bad"},
        body={"event": "SMS", "result": "{}"},
    )
    resp = await handle(req, env, "/webhooks/zadarma", "POST")
    assert resp is not None
    assert resp.status == 401


@pytest.mark.asyncio
async def test_zadarma_inserts_inbound_sms():
    secret = "zad-secret"
    env = _Env(ZADARMA_API_SECRET=secret)
    result_raw = json.dumps(
        {
            "event": "SMS",
            "caller_id": "5551234567",
            "caller_did": "8005551212",
            "text": "stop please",
        }
    )
    req = _FakeRequest(
        headers={
            "content-type": "application/json",
            "Signature": _sign(secret, result_raw),
        },
        body={
            "event": "SMS",
            "result": result_raw,
            "caller_id": "5551234567",
            "caller_did": "8005551212",
            "text": "stop please",
        },
    )
    resp = await handle(req, env, "/webhooks/zadarma", "POST")
    assert resp is not None
    body = _body(resp)
    assert body["ok"] is True
    assert body["inserted"] is True
    rows = await InboundTextsRepo(D1(env.DB)).list()
    assert len(rows) == 1
    assert rows[0]["from_number"] == "+15551234567"
    assert rows[0]["provider"] == "zadarma"


@pytest.mark.asyncio
async def test_zadarma_ignores_non_sms_event():
    secret = "zad-secret"
    env = _Env(ZADARMA_API_SECRET=secret)
    result_raw = '{"event":"NOTIFY_START"}'
    req = _FakeRequest(
        headers={
            "content-type": "application/json",
            "Signature": _sign(secret, result_raw),
        },
        body={"event": "NOTIFY_START", "result": result_raw},
    )
    resp = await handle(req, env, "/webhooks/zadarma", "POST")
    assert resp is not None
    assert _body(resp) == {"ok": True, "ignored": "NOTIFY_START"}


@pytest.mark.asyncio
async def test_notify_unauthorized_without_session():
    env = _Env(RESEND_API_KEY="k")
    req = _FakeRequest(
        url="https://worker.test/api/notify",
        headers={"content-type": "application/json"},
        body={"subject": "Hi", "text": "Body"},
    )
    resp = await handle(req, env, "/api/notify", "POST")
    assert resp is not None
    assert resp.status == 401


@pytest.mark.asyncio
async def test_notify_forbidden_for_operator(monkeypatch):
    conn = _new_conn()
    env = _Env(conn, RESEND_API_KEY="k")
    db = D1(env.DB)
    await UsersRepo(db).create(
        id="u1",
        email="op@example.com",
        password_hash=await hash_password("x"),
        role="operator",
    )
    await SessionsRepo(db).create(
        user_id="u1", token="tok-op", expires_at=new_expiry()
    )

    async def boom(*_a, **_k):
        raise AssertionError("should not send")

    monkeypatch.setattr(routes_mod, "send_desk_email", boom)
    req = _FakeRequest(
        url="https://worker.test/api/notify",
        headers={
            "content-type": "application/json",
            "cookie": "session=tok-op",
        },
        body={"subject": "Hi", "text": "Body"},
    )
    resp = await handle(req, env, "/api/notify", "POST")
    assert resp is not None
    assert resp.status == 403


@pytest.mark.asyncio
async def test_notify_superadmin_sends(monkeypatch):
    conn = _new_conn()
    env = _Env(conn, RESEND_API_KEY="re_test")
    db = D1(env.DB)
    await UsersRepo(db).create(
        id="u2",
        email="boss@example.com",
        password_hash=await hash_password("x"),
        role="superadmin",
    )
    await SessionsRepo(db).create(
        user_id="u2", token="tok-sa", expires_at=new_expiry()
    )

    async def fake_send(env_arg, payload):
        assert payload["subject"] == "Desk ping"
        return {"id": "email_abc"}

    monkeypatch.setattr(routes_mod, "send_desk_email", fake_send)
    req = _FakeRequest(
        url="https://worker.test/api/notify",
        headers={
            "content-type": "application/json",
            "cookie": "session=tok-sa",
        },
        body={"subject": "Desk ping", "text": "hello"},
    )
    resp = await handle(req, env, "/api/notify", "POST")
    assert resp is not None
    assert resp.status == 200
    assert _body(resp) == {"ok": True, "id": "email_abc"}
