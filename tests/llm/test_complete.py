"""Tests for `neocortex.llm.complete.chat_complete`."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest

from neocortex.llm.complete import chat_complete, extract_message_text


class _FakeUsageDB:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def run(self, sql: str, *params: Any) -> dict:
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("INSERT INTO PROVIDER_USAGE"):
            row_id, provider, operation, credits, cost_usd, meta_json, created_at = params
            self.rows.append(
                {
                    "id": row_id,
                    "provider": provider,
                    "operation": operation,
                    "credits_used": credits,
                    "estimated_cost_usd": cost_usd,
                    "meta_json": meta_json,
                    "created_at": created_at,
                }
            )
            return {"changes": 1, "last_row_id": None}
        raise NotImplementedError(sql)

    async def all(self, sql: str, *params: Any) -> list[dict]:
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT CREDITS_USED, ESTIMATED_COST_USD"):
            return []
        raise NotImplementedError(sql)

    async def first(self, sql: str, *params: Any) -> dict | None:
        raise NotImplementedError(sql)


class _RawDB:
    """Raw binding that D1 wraps — budget goes through D1(env.DB)."""

    def __init__(self, inner: _FakeUsageDB) -> None:
        self._inner = inner

    def prepare(self, sql: str):
        return _RawStmt(self._inner, sql)


class _RawStmt:
    def __init__(self, inner: _FakeUsageDB, sql: str) -> None:
        self._inner = inner
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> _RawStmt:
        self._params = params
        return self

    async def run(self):
        normalized = " ".join(self._sql.split()).upper()
        if normalized.startswith("SELECT CREDITS_USED"):
            rows = await self._inner.all(self._sql, *self._params)
            return types.SimpleNamespace(success=True, results=rows, meta={})
        if normalized.startswith("INSERT INTO PROVIDER_USAGE"):
            await self._inner.run(self._sql, *self._params)
            return types.SimpleNamespace(success=True, results=[], meta={"changes": 1})
        raise NotImplementedError(self._sql)

    async def first(self):
        return None


class _FakeAI:
    def __init__(self, text: str = "from workers-ai") -> None:
        self.text = text
        self.calls = 0

    async def run(self, model: str, payload: dict) -> dict:
        self.calls += 1
        return {"response": self.text}


class _FakeFetchResponse:
    def __init__(self, status: int, body: dict | str) -> None:
        self.status = status
        self._body = body if isinstance(body, str) else json.dumps(body)

    async def text(self) -> str:
        return self._body


@pytest.fixture
def usage_env(monkeypatch):
    db = _FakeUsageDB()
    env = types.SimpleNamespace(
        DB=_RawDB(db),
        AI=_FakeAI(),
        OPENROUTER_API_KEY="",
        OPENROUTER_MODEL="",
    )
    env._usage = db
    return env


def test_extract_message_text_openai_shape():
    assert (
        extract_message_text(
            {"choices": [{"message": {"content": "hello"}}]}
        )
        == "hello"
    )


@pytest.mark.asyncio
async def test_chat_complete_falls_back_to_workers_ai_without_key(usage_env):
    text, plan = await chat_complete(
        usage_env,
        task="icp_generation",
        messages=[{"role": "user", "content": "hi"}],
    )
    assert text == "from workers-ai"
    assert plan.provider == "workers-ai"
    assert usage_env.AI.calls == 1
    assert usage_env._usage.rows[0]["provider"] == "workers-ai"


@pytest.mark.asyncio
async def test_chat_complete_prefers_openrouter_when_keyed(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"

    async def fake_fetch(url, method="GET", headers=None, body=None):
        assert "openrouter.ai" in url
        assert headers["Authorization"] == "Bearer sk-or-test"
        payload = json.loads(body)
        assert payload["model"].endswith(":free") or payload["model"]
        return _FakeFetchResponse(
            200,
            {"choices": [{"message": {"content": "from openrouter"}}]},
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    text, plan = await chat_complete(
        usage_env,
        task="icp_generation",
        messages=[{"role": "user", "content": "hi"}],
    )
    assert text == "from openrouter"
    assert plan.provider == "openrouter"
    assert usage_env.AI.calls == 0
    assert usage_env._usage.rows[0]["provider"] == "openrouter"


@pytest.mark.asyncio
async def test_chat_complete_openrouter_model_override(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    usage_env.OPENROUTER_MODEL = "openai/gpt-4o-mini"
    seen: dict[str, Any] = {}

    async def fake_fetch(url, method="GET", headers=None, body=None):
        seen.update(json.loads(body))
        return _FakeFetchResponse(
            200, {"choices": [{"message": {"content": "ok"}}]}
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    await chat_complete(
        usage_env,
        task="analysis",
        messages=[{"role": "user", "content": "x"}],
    )
    assert seen["model"] == "openai/gpt-4o-mini"
