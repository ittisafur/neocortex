"""Unit tests for `neocortex.voice.zadarma` (signature, SMS extract, cost cache)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import types
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

# Install a minimal `workers` before importing voice modules that pull it in.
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

        async def _fake_fetch(url: str, **kwargs: Any) -> Any:
            raise RuntimeError(f"unexpected fetch: {url}")

        _fw.Response = _FakeResponse
        _fw.fetch = _fake_fetch
        sys.modules["workers"] = _fw

if not hasattr(sys.modules["workers"], "fetch"):

    async def _fake_fetch2(url: str, **kwargs: Any) -> Any:
        raise RuntimeError(f"unexpected fetch: {url}")

    sys.modules["workers"].fetch = _fake_fetch2

from voice_fakes import FakeD1
from neocortex.db.session import Database
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.voice import zadarma as zadarma_mod
from neocortex.voice.zadarma import (
    extract_sms,
    get_cached_zadarma_cost,
    verify_zadarma_signature,
)


def _sign(secret: str, result_raw: str) -> str:
    raw = hmac.new(secret.encode(), result_raw.encode(), hashlib.sha1).digest()
    return base64.b64encode(raw).decode()


def test_verify_signature_accepts_raw_b64_and_hex_b64():
    secret = "test-secret"
    result_raw = '{"event":"SMS"}'
    raw = hmac.new(secret.encode(), result_raw.encode(), hashlib.sha1).digest()
    raw_b64 = base64.b64encode(raw).decode()
    hex_b64 = base64.b64encode(raw.hex().encode()).decode()
    assert verify_zadarma_signature(secret, result_raw, raw_b64)
    assert verify_zadarma_signature(secret, result_raw, hex_b64)
    assert not verify_zadarma_signature(secret, result_raw, "nope")
    assert not verify_zadarma_signature("", result_raw, raw_b64)
    assert not verify_zadarma_signature(secret, result_raw, None)


def test_extract_sms_from_flat_and_nested_result():
    flat = extract_sms(
        {
            "event": "SMS",
            "caller_id": "5551234567",
            "caller_did": "+18005551212",
            "text": "hello",
        }
    )
    assert flat is None

    nested = extract_sms(
        {
            "result": json.dumps(
                {
                    "event": "SMS",
                    "caller_id": "+15551234567",
                    "caller_did": "+18005551212",
                    "message": "nested",
                }
            )
        }
    )
    assert nested is not None
    assert nested["body"] == "nested"
    assert extract_sms({"event": "SMS"}) is None

    numeric = extract_sms(
        {
            "result": json.dumps(
                {
                    "event": "SMS",
                    "caller_id": 5551234567,
                    "caller_did": 8005551212,
                    "text": "numeric",
                }
            ),
            "caller_id": "5550001111",
            "caller_did": "8005550000",
            "text": "unsigned",
        }
    )
    assert numeric is not None
    assert numeric["from"] == "5551234567"
    assert numeric["to"] == "8005551212"
    assert numeric["body"] == "numeric"

    blank_signed = extract_sms(
        {
            "result": json.dumps(
                {
                    "event": "SMS",
                    "caller_id": "5551234567",
                    "caller_did": "8005551212",
                    "text": "",
                }
            ),
            "text": "FILLED FROM UNSIGNED",
        }
    )
    assert blank_signed is None

    non_string_signed = extract_sms(
        {
            "result": json.dumps(
                {
                    "event": "SMS",
                    "caller_id": "5551234567",
                    "caller_did": "8005551212",
                    "text": ["not", "a", "string"],
                }
            ),
            "text": "FILLED FROM UNSIGNED",
        }
    )
    assert non_string_signed is None

    signed_wins = extract_sms(
        {
            "event": "NOTIFY_START",
            "caller_id": "5550000000",
            "caller_did": "8005550000",
            "text": "EVIL",
            "result": json.dumps(
                {
                    "event": "SMS",
                    "caller_id": "+15551234567",
                    "caller_did": "+18005551212",
                    "text": "signed text",
                }
            ),
        }
    )
    assert signed_wins is not None
    assert signed_wins["event"] == "SMS"
    assert signed_wins["from"] == "+15551234567"
    assert signed_wins["to"] == "+18005551212"
    assert signed_wins["body"] == "signed text"


class _FetchResp:
    def __init__(self, status: int, data: dict) -> None:
        self.status = status
        self._data = data

    async def json(self) -> dict:
        return self._data


class _RecordingFetch:
    def __init__(self, responses: dict[str, _FetchResp]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    async def __call__(self, url: str, **kwargs: Any) -> _FetchResp:
        self.calls.append(url)
        for key, resp in self.responses.items():
            if key in url:
                return resp
        return _FetchResp(500, {})


class _Env:
    def __init__(self, db: Any, **kwargs: Any) -> None:
        self.DB = db
        for k, v in kwargs.items():
            setattr(self, k, v)


# Minimal raw D1 binding so get_cached_zadarma_cost can use Database(env.DB).
class _Stmt:
    def __init__(self, conn, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple = ()

    def bind(self, *params):
        self._params = params
        return self

    async def run(self):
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

    async def first(self):
        cur = self._conn.execute(self._sql, self._params)
        row = cur.fetchone()
        return dict(row) if row else None


class _RawDB:
    def __init__(self, fake: FakeD1) -> None:
        self._conn = fake._conn
        import importlib.util
        from pathlib import Path

        support_path = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
        spec = importlib.util.spec_from_file_location("neocortex_test_db_support_zadarma", support_path)
        support = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(support)
        self.sqlalchemy_engine = support.engine_from_connection(self._conn)

    def prepare(self, sql: str) -> _Stmt:
        return _Stmt(self._conn, sql)


@pytest.mark.asyncio
async def test_get_cached_zadarma_cost_uses_fresh_cache(monkeypatch):
    fake = FakeD1()
    env = _Env(_RawDB(fake), ZADARMA_API_KEY="k", ZADARMA_API_SECRET="s")
    cached = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "range_key": "7d",
        "billed_usd": 1.25,
        "balance_usd": 42.0,
        "currency": "USD",
    }
    await RuntimeSettingsRepo(Database(env.DB)).set(
        zadarma_mod.CACHE_KEY, json.dumps(cached)
    )

    async def boom(*_a, **_k):
        raise AssertionError("should not fetch")

    monkeypatch.setattr(zadarma_mod, "fetch", boom)
    snap = await get_cached_zadarma_cost(
        env,
        {
            "key": "7d",
            "from": "2026-10-01T00:00:00Z",
            "to": "2026-10-08T00:00:00Z",
        },
    )
    assert snap == {"billed_usd": 1.25, "balance_usd": 42.0, "currency": "USD"}


@pytest.mark.asyncio
async def test_get_cached_zadarma_cost_fetches_and_caches(monkeypatch):
    fake = FakeD1()
    env = _Env(_RawDB(fake), ZADARMA_API_KEY="k", ZADARMA_API_SECRET="s")
    recording = _RecordingFetch(
        {
            "/v1/info/balance/": _FetchResp(200, {"balance": "10.5", "currency": "USD"}),
            "/v1/statistics/": _FetchResp(200, {"spent": "2.25"}),
        }
    )
    monkeypatch.setattr(zadarma_mod, "fetch", recording)
    snap = await get_cached_zadarma_cost(
        env,
        {
            "key": "7d",
            "from": "2026-10-01T00:00:00.000Z",
            "to": "2026-10-08T00:00:00.000Z",
        },
    )
    assert snap["billed_usd"] == 2.25
    assert snap["balance_usd"] == 10.5
    assert len(recording.calls) == 2
    raw = await RuntimeSettingsRepo(Database(env.DB)).get(zadarma_mod.CACHE_KEY)
    assert json.loads(raw)["billed_usd"] == 2.25


@pytest.mark.asyncio
async def test_get_cached_zadarma_cost_stale_without_keys_returns_cache():
    fake = FakeD1()
    env = _Env(_RawDB(fake))  # no API keys
    stale = {
        "fetched_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
        "range_key": "7d",
        "billed_usd": 9.0,
        "balance_usd": 1.0,
        "currency": "EUR",
    }
    await RuntimeSettingsRepo(Database(env.DB)).set(
        zadarma_mod.CACHE_KEY, json.dumps(stale)
    )
    snap = await get_cached_zadarma_cost(
        env,
        {"key": "7d", "from": "2026-10-01T00:00:00Z", "to": "2026-10-08T00:00:00Z"},
    )
    assert snap == {"billed_usd": 9.0, "balance_usd": 1.0, "currency": "EUR"}


def test_sign_helper_used_by_webhook_tests():
    # Sanity: keep helper aligned with verify.
    assert verify_zadarma_signature("s", "payload", _sign("s", "payload"))
