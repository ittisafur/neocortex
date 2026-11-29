"""Tests for `neocortex.llm.routes.handle` — `GET /api/llm/budget` + auth gate."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest

# routes imports workers.Response; mirror jobs/knowledge conftest bootstrap.
if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        fake_workers = types.ModuleType("workers")

        class _FakeResponse:
            def __init__(
                self, body: str = "", status: int = 200, headers: dict | None = None
            ) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        fake_workers.Response = _FakeResponse
        sys.modules["workers"] = fake_workers

from neocortex.llm.routes import handle


class FakeRequest:
    def __init__(self, headers: dict | None = None) -> None:
        self.headers = headers or {}


class FakeD1:
    """Raw binding for `env.DB` — budget queries go through `D1(env.DB)`."""

    def prepare(self, sql: str) -> "_Stmt":
        return _Stmt(sql)


class _Stmt:
    def __init__(self, sql: str) -> None:
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_Stmt":
        self._params = params
        return self

    async def first(self) -> dict | None:
        return None

    async def run(self) -> Any:
        return types.SimpleNamespace(success=True, results=[], meta={})


class FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeD1()
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = FakeEnv()
    assert await handle(FakeRequest(), env, "/api/other", "GET") is None
    assert await handle(FakeRequest(), env, "/api/llm/budget", "POST") is None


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
