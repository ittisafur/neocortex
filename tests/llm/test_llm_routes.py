"""Tests for `neocortex.llm.routes` — `GET /api/llm/budget` + auth gate."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_llm_routes", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


class FakeRequest:
    def __init__(self, headers: dict | None = None) -> None:
        self.headers = headers or {}


class FakeEnv:
    def __init__(self) -> None:
        engine = _support.make_engine()
        self.DB = _support.make_binding(engine)
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = FakeEnv()
    other = await handle(FakeRequest(), env, "/api/other", "GET")
    assert other.status == 404
    assert json.loads(other.body) == {"error": "not found", "path": "/api/other"}
    wrong_method = await handle(FakeRequest(), env, "/api/llm/budget", "POST")
    assert wrong_method.status == 404
    assert json.loads(wrong_method.body) == {
        "error": "not found",
        "path": "/api/llm/budget",
    }


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/api/llm/budget", "GET")
    assert resp is not None
    assert resp.status == 401


@pytest.mark.asyncio
async def test_budget_happy_path_with_bearer():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/llm/budget",
        "GET",
    )
    assert resp is not None
    assert resp.status == 200
    body = json.loads(resp.body)
    assert body["ok"] is True
    assert "usage" in body


@pytest.mark.asyncio
async def test_budget_uses_one_grouped_usage_query(monkeypatch):
    from neocortex.llm.router import known_providers

    env = FakeEnv()
    statements: list[str] = []
    env.DB._conn.set_trace_callback(statements.append)
    called = {"today": 0, "grouped": 0}
    real_grouped = __import__(
        "neocortex.llm.budget", fromlist=["usage_today_for"]
    ).usage_today_for

    async def grouped(db, providers):
        called["grouped"] += 1
        return await real_grouped(db, providers)

    async def today(db, provider):
        called["today"] += 1
        raise AssertionError("budget route must not loop usage_today")

    monkeypatch.setattr("neocortex.llm.routes.budget.usage_today_for", grouped)
    monkeypatch.setattr("neocortex.llm.routes.budget.usage_today", today)

    resp = await handle(
        FakeRequest(headers=_auth_headers(env)),
        env,
        "/api/llm/budget",
        "GET",
    )
    env.DB._conn.set_trace_callback(None)
    assert resp.status == 200
    body = json.loads(resp.body)
    assert list(body["usage"]) == sorted(known_providers())
    assert called == {"today": 0, "grouped": 1}
    selects = [
        sql
        for sql in statements
        if "provider_usage" in sql.lower() and sql.lstrip().lower().startswith("select")
    ]
    assert len(selects) == 1
