"""Login and seed rate limiting via FastAPI `call(...)`."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import app, call as handle
from neocortex.auth.password import hash_password
from neocortex.auth.rate_limit import (
    LOGIN_EMAIL_LIMITER,
    LOGIN_IP_LIMITER,
    login_email_key,
    login_ip_key,
)
from neocortex.db.session import Database
from neocortex.db.repos.users import UsersRepo

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = _ROOT / "tests" / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_rate_limit", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

_RATE_LIMIT_BODY = {
    "ok": False,
    "error": "too many login attempts, try again in a minute",
}
_PASSWORD = "correct-horse"
_EMAIL = "owner@example.com"
_IP = "203.0.113.10"


class FakeLimiter:
    def __init__(self, max_calls: int) -> None:
        self.max_calls = max_calls
        self.counts: dict[str, int] = {}
        self.keys: list[str] = []

    async def limit(self, key: str) -> Any:
        self.keys.append(key)

        class _Result:
            success = False

        result = _Result()
        self.counts[key] = self.counts.get(key, 0) + 1
        result.success = self.counts[key] <= self.max_calls
        return result


class RaisingLimiter:
    async def limit(self, key: str) -> Any:
        raise RuntimeError(f"limiter exploded for {key}")


class FakeRequest:
    def __init__(
        self,
        *,
        headers: dict | None = None,
        body: dict | None = None,
    ) -> None:
        self.headers = headers or {}
        self._body = body
        self.json_reads = 0

    async def json(self) -> dict:
        self.json_reads += 1
        return self._body or {}

    async def text(self) -> str:
        self.json_reads += 1
        return json.dumps(self._body or {})


class CountingDB:
    def __init__(self) -> None:
        engine = _support.make_engine()
        self._inner = _support.make_binding(engine)
        self.sqlalchemy_engine = engine
        self._conn = self._inner._conn
        self.prepare_calls = 0
        self._execute = engine.dialect  # keep a live engine ref
        self._orig_connect = engine.connect

        def _counting_connect(*args: Any, **kwargs: Any) -> Any:
            self.prepare_calls += 1
            return self._orig_connect(*args, **kwargs)

        engine.connect = _counting_connect  # type: ignore[method-assign]

    def prepare(self, sql: str) -> Any:
        self.prepare_calls += 1
        return self._inner.prepare(sql)


class FakeEnv:
    def __init__(
        self,
        *,
        ip_limit: int = 10,
        email_limit: int = 20,
        db: Any = None,
        with_limiters: bool = True,
        raising: bool = False,
    ) -> None:
        self.DB = db if db is not None else CountingDB()
        self.SEED_ADMIN_PASSWORD = "seed-secret"
        if with_limiters:
            if raising:
                self.LOGIN_IP_LIMITER = RaisingLimiter()
                self.LOGIN_EMAIL_LIMITER = RaisingLimiter()
            else:
                self.LOGIN_IP_LIMITER = FakeLimiter(ip_limit)
                self.LOGIN_EMAIL_LIMITER = FakeLimiter(email_limit)


async def _seed_user(env: FakeEnv, *, email: str = _EMAIL, password: str = _PASSWORD) -> None:
    await UsersRepo(Database(env.DB)).create(
        id="u1",
        email=email,
        name="Owner",
        password_hash=await hash_password(password),
        role="admin",
    )


def _login_headers(ip: str | None = _IP, **extra: str) -> dict[str, str]:
    headers = dict(extra)
    if ip is not None:
        headers["cf-connecting-ip"] = ip
    return headers


async def _login(
    env: FakeEnv,
    *,
    email: str = _EMAIL,
    password: str = "wrong-password",
    ip: str | None = _IP,
    headers: dict | None = None,
    request: FakeRequest | None = None,
) -> Any:
    req = request or FakeRequest(
        headers=headers if headers is not None else _login_headers(ip),
        body={"email": email, "password": password},
    )
    return await handle(req, env, "/api/auth/login", "POST")


def _assert_rate_limited(resp: Any) -> None:
    assert resp is not None
    assert resp.status == 429
    assert json.loads(resp.body) == _RATE_LIMIT_BODY
    retry = None
    headers = resp.headers
    if hasattr(headers, "get"):
        retry = headers.get("Retry-After") or headers.get("retry-after")
    assert retry == "60"


def _combined_logs(capsys: pytest.CaptureFixture[str]) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


@pytest.mark.asyncio
async def test_login_allowed_up_to_ip_limit_then_429():
    env = FakeEnv()
    await _seed_user(env)
    for _ in range(10):
        resp = await _login(env)
        assert resp.status == 401
    blocked = await _login(env)
    _assert_rate_limited(blocked)


@pytest.mark.asyncio
async def test_correct_password_refused_while_ip_blocked():
    env = FakeEnv()
    await _seed_user(env)
    for _ in range(10):
        assert (await _login(env)).status == 401
    blocked = await _login(env, password=_PASSWORD)
    _assert_rate_limited(blocked)


@pytest.mark.asyncio
async def test_blocked_login_does_not_query_d1_or_hash(monkeypatch):
    env = FakeEnv()
    await _seed_user(env)
    for _ in range(10):
        await _login(env)

    hashed = {"n": 0}

    async def _boom_verify(*_args: Any, **_kwargs: Any) -> bool:
        hashed["n"] += 1
        raise AssertionError("password hashing ran while rate limited")

    monkeypatch.setattr("neocortex.auth.routes.verify_password", _boom_verify)

    class ExplodingDB:
        sqlalchemy_engine = None

        def prepare(self, sql: str) -> Any:
            raise AssertionError(f"D1 queried while rate limited: {sql}")

    env.DB = ExplodingDB()
    req = FakeRequest(
        headers=_login_headers(),
        body={"email": _EMAIL, "password": _PASSWORD},
    )
    blocked = await _login(env, request=req)
    _assert_rate_limited(blocked)
    assert req.json_reads == 0
    assert hashed["n"] == 0


async def _asgi_login(env: FakeEnv, *, body: bytes, headers: dict[str, str]):
    reads = {"n": 0}
    messages: list[dict] = []
    header_pairs = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in headers.items()
    ]

    async def receive() -> dict:
        reads["n"] += 1
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/auth/login",
        "raw_path": b"/api/auth/login",
        "query_string": b"",
        "headers": header_pairs,
        "client": ("testclient", 50000),
        "server": ("test", 80),
        "env": env,
    }
    await app(scope, receive, send)
    status = 500
    raw = b""
    for message in messages:
        if message["type"] == "http.response.start":
            status = int(message["status"])
        elif message["type"] == "http.response.body":
            raw += message.get("body") or b""
    return status, raw, reads["n"]


@pytest.mark.asyncio
async def test_ip_429_does_not_read_asgi_body():
    env = FakeEnv()
    await _seed_user(env)
    for _ in range(10):
        await _login(env)
    body = json.dumps({"email": _EMAIL, "password": _PASSWORD}).encode("utf-8")
    status, raw, reads = await _asgi_login(
        env, body=body, headers=_login_headers()
    )
    assert status == 429
    assert json.loads(raw) == _RATE_LIMIT_BODY
    assert reads == 0


@pytest.mark.asyncio
async def test_email_429_does_not_query_d1():
    env = FakeEnv()
    await _seed_user(env)
    for i in range(20):
        resp = await _login(env, ip=f"198.51.100.{i + 1}")
        assert resp.status == 401
    db = env.DB
    assert isinstance(db, CountingDB)
    db.prepare_calls = 0
    blocked = await _login(env, ip="198.51.100.200", password=_PASSWORD)
    _assert_rate_limited(blocked)
    assert db.prepare_calls == 0


@pytest.mark.asyncio
async def test_email_limit_blocks_after_twenty_across_ips():
    env = FakeEnv()
    await _seed_user(env)
    for i in range(20):
        resp = await _login(env, ip=f"198.51.100.{i + 1}")
        assert resp.status == 401
    blocked = await _login(env, ip="198.51.100.200", password=_PASSWORD)
    _assert_rate_limited(blocked)


@pytest.mark.asyncio
async def test_ip_and_email_limits_are_independent():
    env = FakeEnv()
    await _seed_user(env)
    for _ in range(10):
        assert (await _login(env, ip="203.0.113.1")).status == 401
    assert (await _login(env, ip="203.0.113.1")).status == 429
    # A different IP can still try the same account.
    other_ip = await _login(env, ip="203.0.113.2")
    assert other_ip.status == 401

    env2 = FakeEnv()
    await _seed_user(env2)
    for i in range(10):
        assert (await _login(env2, email=_EMAIL, ip=f"192.0.2.{i + 1}")).status == 401
    # Same IP budget is unused for a different email until the IP cap.
    other_email = await _login(
        env2, email="other@example.com", ip="192.0.2.1", password="nope"
    )
    assert other_email.status == 401


@pytest.mark.asyncio
async def test_email_case_and_whitespace_share_a_key():
    env = FakeEnv()
    await _seed_user(env)
    variants = [
        "owner@example.com",
        " Owner@Example.COM ",
        "OWNER@EXAMPLE.COM",
    ]
    for i in range(20):
        email = variants[i % len(variants)]
        resp = await _login(env, email=email, ip=f"198.51.100.{i + 1}")
        assert resp.status == 401
    blocked = await _login(
        env, email="  owner@example.com  ", ip="198.51.100.50", password=_PASSWORD
    )
    _assert_rate_limited(blocked)
    keys = env.LOGIN_EMAIL_LIMITER.keys
    assert keys
    assert len(set(keys)) == 1
    assert keys[0] == login_email_key(_EMAIL)


@pytest.mark.asyncio
async def test_ipv6_is_keyed_by_slash_64():
    env = FakeEnv()
    await _seed_user(env)
    same_net = [
        "2001:db8:1:2:aaaa::1",
        "2001:db8:1:2:bbbb::2",
        "2001:db8:1:2:ffff:ffff:ffff:ffff",
    ]
    for i in range(10):
        resp = await _login(env, ip=same_net[i % len(same_net)])
        assert resp.status == 401
    blocked = await _login(env, ip="2001:db8:1:2::abcd")
    _assert_rate_limited(blocked)

    other = await _login(env, ip="2001:db8:1:3::1")
    assert other.status == 401
    assert login_ip_key(FakeRequest(headers={"cf-connecting-ip": same_net[0]})) == (
        login_ip_key(FakeRequest(headers={"cf-connecting-ip": same_net[1]}))
    )


@pytest.mark.asyncio
async def test_x_forwarded_for_is_ignored():
    env = FakeEnv()
    await _seed_user(env)
    for i in range(10):
        headers = {
            "x-forwarded-for": f"198.51.100.{i + 1}",
            "cf-connecting-ip": _IP,
        }
        resp = await _login(env, headers=headers)
        assert resp.status == 401
    blocked = await _login(
        env,
        headers={"x-forwarded-for": "192.0.2.99", "cf-connecting-ip": _IP},
    )
    _assert_rate_limited(blocked)

    env2 = FakeEnv()
    await _seed_user(env2)
    for i in range(10):
        resp = await _login(env2, headers={"x-forwarded-for": f"203.0.113.{i + 1}"})
        assert resp.status == 401
    # Missing cf-connecting-ip shares the unknown bucket, regardless of XFF.
    blocked_unknown = await _login(
        env2, headers={"x-forwarded-for": "192.0.2.1"}
    )
    _assert_rate_limited(blocked_unknown)


@pytest.mark.asyncio
async def test_seed_is_ip_limited_with_its_own_prefix():
    env = FakeEnv()
    headers = {
        "cf-connecting-ip": _IP,
        "authorization": "Bearer wrong-seed",
    }
    for _ in range(10):
        resp = await handle(FakeRequest(headers=headers), env, "/api/auth/seed", "POST")
        assert resp.status == 401
    blocked = await handle(
        FakeRequest(
            headers={
                "cf-connecting-ip": _IP,
                "authorization": f"Bearer {env.SEED_ADMIN_PASSWORD}",
            }
        ),
        env,
        "/api/auth/seed",
        "POST",
    )
    _assert_rate_limited(blocked)

    # Login from the same IP still has its own budget.
    await _seed_user(env)
    login = await _login(env, password=_PASSWORD)
    assert login.status == 200
    seed_keys = env.LOGIN_IP_LIMITER.keys
    assert any(key.startswith("seed-ip:") for key in seed_keys)
    assert any(key.startswith("login-ip:") for key in seed_keys)


@pytest.mark.asyncio
async def test_missing_binding_allows_and_logs(capsys):
    env = FakeEnv(with_limiters=False)
    await _seed_user(env)
    resp = await _login(env, password=_PASSWORD)
    assert resp.status == 200
    logs = _combined_logs(capsys)
    assert "login_rate_limit_unavailable" in logs
    assert _EMAIL not in logs
    assert _IP not in logs
    assert _PASSWORD not in logs


@pytest.mark.asyncio
async def test_raising_binding_allows_and_logs(capsys):
    env = FakeEnv(raising=True)
    await _seed_user(env)
    resp = await _login(env, password=_PASSWORD)
    assert resp.status == 200
    logs = _combined_logs(capsys)
    assert "login_rate_limit_unavailable" in logs
    assert _EMAIL not in logs
    assert _IP not in logs
    assert _PASSWORD not in logs
    assert "limiter exploded" not in logs


@pytest.mark.asyncio
async def test_rate_limit_logs_omit_email_ip_and_password(capsys):
    env = FakeEnv()
    await _seed_user(env)
    secret = "super-secret-password"
    for _ in range(10):
        await _login(env, password=secret)
    blocked = await _login(env, password=secret)
    _assert_rate_limited(blocked)
    logs = _combined_logs(capsys)
    assert "login_rate_limited" in logs
    assert '"scope": "ip"' in logs
    assert _EMAIL not in logs
    assert _IP not in logs
    assert secret not in logs
    assert _PASSWORD not in logs


@pytest.mark.asyncio
async def test_unknown_account_gets_the_same_429():
    env = FakeEnv()
    for i in range(20):
        resp = await _login(
            env, email="nobody@example.com", ip=f"198.51.100.{i + 1}"
        )
        assert resp.status == 401
    blocked = await _login(env, email="nobody@example.com", ip="198.51.100.80")
    _assert_rate_limited(blocked)


def test_wrangler_defines_both_login_rate_limiters():
    raw = (_ROOT / "wrangler.jsonc").read_text()
    stripped = re.sub(r"^\s*//.*$", "", raw, flags=re.MULTILINE)
    config = json.loads(stripped)
    bindings = {item["name"]: item for item in config["ratelimits"]}
    ip = bindings[LOGIN_IP_LIMITER]
    email = bindings[LOGIN_EMAIL_LIMITER]
    assert ip["namespace_id"] == "7403101"
    assert ip["simple"] == {"limit": 10, "period": 60}
    assert email["namespace_id"] == "7403102"
    assert email["simple"] == {"limit": 20, "period": 60}
    assert ip["namespace_id"] != email["namespace_id"]
    assert str(ip["namespace_id"]).isdigit() and int(ip["namespace_id"]) > 0
    assert str(email["namespace_id"]).isdigit() and int(email["namespace_id"]) > 0
