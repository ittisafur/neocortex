"""Tests for `neocortex.llm.complete.chat_complete`."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from neocortex.llm.complete import chat_complete, extract_message_text

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_llm_complete", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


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
    engine = _support.make_engine()
    binding = _support.make_binding(engine)
    env = types.SimpleNamespace(
        DB=binding,
        AI=_FakeAI(),
        OPENROUTER_API_KEY="",
        OPENROUTER_MODEL="",
    )
    env._conn = binding._conn
    return env


def _usage_rows(env) -> list[dict]:
    cur = env._conn.execute("SELECT * FROM provider_usage")
    return [dict(row) for row in cur.fetchall()]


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
    assert _usage_rows(usage_env)[0]["provider"] == "workers-ai"


@pytest.mark.asyncio
async def test_chat_complete_prefers_openrouter_when_keyed(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"

    async def fake_fetch(url, method="GET", headers=None, body=None):
        assert "openrouter.ai" in url
        assert headers["Authorization"] == "Bearer sk-or-test"
        payload = json.loads(body)
        assert payload["model"] == "deepseek/deepseek-chat-v3"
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
    assert _usage_rows(usage_env)[0]["provider"] == "openrouter"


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


@pytest.mark.asyncio
async def test_chat_complete_builds_settings_once(usage_env, monkeypatch):
    from neocortex.settings import Settings

    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    calls = {"n": 0}
    real = Settings.from_env

    def counting(env):
        calls["n"] += 1
        return real(env)

    monkeypatch.setattr("neocortex.llm.complete.Settings.from_env", counting)

    async def fake_fetch(url, method="GET", headers=None, body=None):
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
    assert calls["n"] == 1
