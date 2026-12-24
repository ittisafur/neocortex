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
async def test_openrouter_model_override_does_not_apply_to_lead_brief(usage_env, monkeypatch):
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
        task="lead_brief",
        messages=[{"role": "user", "content": "x"}],
    )
    assert seen["model"] == "deepseek/deepseek-v4.1-flash"


@pytest.mark.asyncio
async def test_openrouter_usage_cost_is_recorded(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"

    async def fake_fetch(url, method="GET", headers=None, body=None):
        return _FakeFetchResponse(
            200,
            {
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"cost": 0.0123},
            },
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    await chat_complete(
        usage_env,
        task="icp_generation",
        messages=[{"role": "user", "content": "x"}],
    )
    row = _usage_rows(usage_env)[0]
    assert row["estimated_cost_usd"] == 0.0123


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


@pytest.mark.asyncio
async def test_existing_task_sends_todays_openrouter_body(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    seen: dict[str, Any] = {}

    async def fake_fetch(url, method="GET", headers=None, body=None):
        seen.update(json.loads(body))
        return _FakeFetchResponse(200, {"choices": [{"message": {"content": "ok"}}]})

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    await chat_complete(
        usage_env,
        task="dossier",
        messages=[{"role": "user", "content": "x"}],
    )
    assert set(seen) == {"model", "messages", "max_tokens", "temperature"}
    assert seen["max_tokens"] == 2048
    assert seen["temperature"] == 0.2
    assert "reasoning" not in seen
    assert "response_format" not in seen


@pytest.mark.asyncio
async def test_json_schema_and_reasoning_off_are_sent(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    seen: dict[str, Any] = {}
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }

    async def fake_fetch(url, method="GET", headers=None, body=None):
        seen.update(json.loads(body))
        return _FakeFetchResponse(
            200,
            {"choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]},
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    text, plan = await chat_complete(
        usage_env,
        task="lead_brief",
        messages=[{"role": "user", "content": "x"}],
        max_tokens=4000,
        json_schema=schema,
        reasoning=False,
    )
    assert text == '{"ok": true}'
    assert plan.model == "deepseek/deepseek-v4.1-flash"
    assert seen["reasoning"] == {"enabled": False}
    assert seen["max_tokens"] == 4000
    fmt = seen["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"] == schema
    assert fmt["json_schema"]["name"] == "lead_brief"


@pytest.mark.asyncio
async def test_schema_400_retries_same_plan_with_json_object(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    bodies: list[dict[str, Any]] = []

    async def fake_fetch(url, method="GET", headers=None, body=None):
        payload = json.loads(body)
        bodies.append(payload)
        if payload.get("response_format", {}).get("type") == "json_schema":
            return _FakeFetchResponse(400, {"error": "schema unsupported"})
        return _FakeFetchResponse(
            200, {"choices": [{"message": {"content": '{"ok": true}'}}]}
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    text, plan = await chat_complete(
        usage_env,
        task="lead_brief",
        messages=[{"role": "user", "content": "x"}],
        json_schema={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        reasoning=False,
    )
    assert text == '{"ok": true}'
    assert plan.model == "deepseek/deepseek-v4.1-flash"
    assert len(bodies) == 2
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[1]["response_format"] == {"type": "json_object"}
    assert bodies[1]["model"] == "deepseek/deepseek-v4.1-flash"


@pytest.mark.asyncio
async def test_finish_reason_length_falls_through_to_next_plan(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"
    models: list[str] = []

    async def fake_fetch(url, method="GET", headers=None, body=None):
        payload = json.loads(body)
        models.append(payload["model"])
        if payload["model"] == "deepseek/deepseek-v4.1-flash":
            return _FakeFetchResponse(
                200,
                {
                    "choices": [
                        {
                            "message": {"content": ""},
                            "finish_reason": "length",
                        }
                    ]
                },
            )
        return _FakeFetchResponse(
            200,
            {"choices": [{"message": {"content": "from backup"}, "finish_reason": "stop"}]},
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    text, plan = await chat_complete(
        usage_env,
        task="lead_brief",
        messages=[{"role": "user", "content": "x"}],
        json_schema={"type": "object", "properties": {}, "additionalProperties": False},
        reasoning=False,
    )
    assert text == "from backup"
    assert plan.model == "anthropic/claude-haiku-5.5"
    assert models[0] == "deepseek/deepseek-v4.1-flash"


@pytest.mark.asyncio
async def test_empty_content_falls_through_to_next_plan(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = "sk-or-test"

    async def fake_fetch(url, method="GET", headers=None, body=None):
        payload = json.loads(body)
        if payload["model"] == "deepseek/deepseek-v4.1-flash":
            return _FakeFetchResponse(
                200, {"choices": [{"message": {"content": "   "}, "finish_reason": "stop"}]}
            )
        return _FakeFetchResponse(
            200, {"choices": [{"message": {"content": "backup json"}}]}
        )

    fake_workers = types.ModuleType("workers")
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    text, plan = await chat_complete(
        usage_env,
        task="pitch",
        messages=[{"role": "user", "content": "x"}],
        json_schema={"type": "object", "properties": {}, "additionalProperties": False},
        reasoning=False,
    )
    assert text == "backup json"
    assert plan.model == "anthropic/claude-haiku-5.5"


@pytest.mark.asyncio
async def test_workers_ai_sends_json_schema_and_falls_back(usage_env, monkeypatch):
    usage_env.OPENROUTER_API_KEY = ""
    calls: list[dict[str, Any]] = []

    class _SchemaAI:
        async def run(self, model: str, payload: dict) -> dict:
            calls.append({"model": model, "payload": payload})
            fmt = payload.get("response_format") or {}
            if fmt.get("type") == "json_schema":
                raise RuntimeError("400 json_schema unsupported")
            return {"response": '{"ok": true}'}

    usage_env.AI = _SchemaAI()
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    text, plan = await chat_complete(
        usage_env,
        task="fact_check",
        messages=[{"role": "user", "content": "x"}],
        json_schema=schema,
        reasoning=False,
    )
    assert text == '{"ok": true}'
    assert plan.model == "@cf/zai-org/glm-4.7-flash"
    assert calls[0]["payload"]["response_format"]["type"] == "json_schema"
    assert calls[0]["payload"]["response_format"]["json_schema"] == schema
    assert calls[1]["payload"]["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_existing_task_workers_ai_payload_unchanged(usage_env):
    seen: dict[str, Any] = {}

    class _CaptureAI:
        async def run(self, model: str, payload: dict) -> dict:
            seen["model"] = model
            seen["payload"] = payload
            return {"response": "from workers-ai"}

    usage_env.AI = _CaptureAI()
    text, plan = await chat_complete(
        usage_env,
        task="icp_generation",
        messages=[{"role": "user", "content": "hi"}],
    )
    assert text == "from workers-ai"
    assert plan.provider == "workers-ai"
    assert set(seen["payload"]) == {"messages", "max_tokens"}


@pytest.mark.asyncio
async def test_a_model_that_hangs_gives_the_next_one_its_turn(usage_env, monkeypatch):
    import asyncio

    import neocortex.llm.complete as complete

    asked: list[str] = []

    async def dispatch(_env, plan, *_args, **_kwargs):
        asked.append(plan.model)
        if len(asked) == 1:
            await asyncio.sleep(30)
        return "from backup", 0.0

    usage_env.OPENROUTER_API_KEY = "test-key"
    monkeypatch.setattr(complete, "_dispatch", dispatch)
    monkeypatch.setattr(complete, "_REPLY_TIMEOUT_SECONDS", 0.05)
    text, plan = await complete.chat_complete(
        usage_env, task="lead_brief", messages=[{"role": "user", "content": "x"}]
    )
    assert text == "from backup"
    assert asked == ["deepseek/deepseek-v4.1-flash", plan.model]
