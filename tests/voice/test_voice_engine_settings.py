"""`voice_engine` / `voice_model` / voice catalog in the runtime settings.

Covers the contract the LiveKit agent reads from `GET /internal/settings`
and the operator `GET/POST /api/settings` validation.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.d1 import D1
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.voice.gates import report_gate
from neocortex.voice.internal_routes import (
    DEFAULT_VOICE,
    DEFAULT_VOICE_ENGINE,
    DEFAULT_VOICE_MODEL,
    normalize_voice,
    normalize_voice_engine,
    normalize_voice_model,
)
from neocortex.voice.internal_routes import handle as handle_internal
from neocortex.voice.routes import handle as handle_api

TOKEN = "agent-secret"
REALTIME_IDS = {
    "cedar",
    "marin",
    "ash",
    "ballad",
    "coral",
    "echo",
    "sage",
    "shimmer",
    "verse",
    "alloy",
}


class _Req:
    def __init__(self, body: Any = None) -> None:
        self._body = body
        self.url = "https://worker.example/x"
        self.headers = {"authorization": f"Bearer {TOKEN}"}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


class _Env:
    def __init__(self) -> None:
        self.DB = FakeRawD1Binding(new_sqlite_conn(include_atlas=True))
        self.AGENT_API_TOKEN = TOKEN
        self.SCOUT_API_TOKEN = "scout-secret"


def _body(resp: Any) -> dict:
    return json.loads(resp.body)


async def _internal_settings(env: _Env) -> dict:
    resp = await handle_internal(_Req(), env, "/internal/settings", "GET")
    assert resp.status == 200
    return _body(resp)


async def _post(env: _Env, body: dict) -> Any:
    return await handle_api(_Req(body), env, "/api/settings", "POST")


async def _stored(env: _Env, key: str) -> str:
    return await RuntimeSettingsRepo(D1(env.DB)).get(key)


async def _unlock_bangla(env: _Env) -> None:
    db = D1(env.DB)
    assert (await report_gate(db, "en_hello", "call-1-1", True))["ok"]
    assert (await report_gate(db, "en_booking", "call-1-2", True))["ok"]


# --- pure normalizers ----------------------------------------------------


def test_defaults():
    assert DEFAULT_VOICE_ENGINE == "realtime"
    assert DEFAULT_VOICE_MODEL == "openai/gpt-realtime-2.1-mini"
    assert DEFAULT_VOICE == "cedar"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("realtime", "realtime"),
        ("pipeline", "pipeline"),
        ("PIPELINE", "pipeline"),
        ("", "realtime"),
        (None, "realtime"),
        ("gemini", "realtime"),
    ],
)
def test_normalize_voice_engine(raw, expected):
    assert normalize_voice_engine(raw) == expected


def test_normalize_voice_model():
    assert normalize_voice_model("openai/gpt-realtime-2.1-mini") == (
        "openai/gpt-realtime-2.1-mini"
    )
    assert normalize_voice_model("gpt-4o") == "openai/gpt-realtime-2.1-mini"
    assert normalize_voice_model(None) == "openai/gpt-realtime-2.1-mini"


@pytest.mark.parametrize("legacy", ["Alnilam", "Puck", "Charon", "", None])
def test_legacy_gemini_voice_maps_to_cedar_for_english(legacy):
    assert normalize_voice(legacy, "en-US", "us") == "cedar"


def test_bangla_voice_kept_for_bangla_market():
    assert normalize_voice("bn-IN-Standard-B", "bn-IN", "bd") == "bn-IN-Standard-B"
    assert normalize_voice("cedar", "en-US", "bd") == "bn-IN-Wavenet-A"
    assert normalize_voice("Alnilam", "bn-IN", "us") == "bn-IN-Wavenet-A"


def test_bangla_voice_not_used_for_english():
    assert normalize_voice("bn-IN-Wavenet-A", "en-US", "us") == "cedar"


# --- GET /internal/settings -----------------------------------------------


@pytest.mark.asyncio
async def test_internal_settings_defaults():
    env = _Env()
    body = await _internal_settings(env)
    assert body["voice_engine"] == "realtime"
    assert body["voice_model"] == "openai/gpt-realtime-2.1-mini"
    assert body["voice"] == "cedar"


@pytest.mark.asyncio
async def test_internal_settings_maps_legacy_voice_without_rewriting_row():
    env = _Env()
    await RuntimeSettingsRepo(D1(env.DB)).set("voice", "Alnilam")
    body = await _internal_settings(env)
    assert body["voice"] == "cedar"
    assert await _stored(env, "voice") == "Alnilam"


@pytest.mark.asyncio
async def test_internal_settings_reads_stored_engine_and_model():
    env = _Env()
    repo = RuntimeSettingsRepo(D1(env.DB))
    await repo.set("voice_engine", "pipeline")
    await repo.set("voice_model", "openai/gpt-realtime-2.1-mini")
    await repo.set("voice", "marin")
    body = await _internal_settings(env)
    assert body["voice_engine"] == "pipeline"
    assert body["voice_model"] == "openai/gpt-realtime-2.1-mini"
    assert body["voice"] == "marin"


@pytest.mark.asyncio
async def test_internal_settings_garbage_stored_values_fall_back():
    env = _Env()
    repo = RuntimeSettingsRepo(D1(env.DB))
    await repo.set("voice_engine", "bogus")
    await repo.set("voice_model", "bogus")
    body = await _internal_settings(env)
    assert body["voice_engine"] == "realtime"
    assert body["voice_model"] == "openai/gpt-realtime-2.1-mini"


@pytest.mark.asyncio
async def test_internal_settings_keeps_bangla_voice_when_unlocked():
    env = _Env()
    await _unlock_bangla(env)
    repo = RuntimeSettingsRepo(D1(env.DB))
    await repo.set("market", "bd")
    await repo.set("language", "bn-IN")
    await repo.set("voice", "bn-IN-Standard-B")
    body = await _internal_settings(env)
    assert body["market"] == "bd"
    assert body["voice"] == "bn-IN-Standard-B"


@pytest.mark.asyncio
async def test_internal_settings_locked_bangla_coerces_to_cedar():
    env = _Env()
    repo = RuntimeSettingsRepo(D1(env.DB))
    await repo.set("market", "bd")
    await repo.set("language", "bn-IN")
    await repo.set("voice", "bn-IN-Standard-B")
    body = await _internal_settings(env)
    assert body["market"] == "us"
    assert body["voice"] == "cedar"


# --- GET/POST /api/settings ----------------------------------------------


@pytest.mark.asyncio
async def test_api_settings_get_exposes_catalog():
    env = _Env()
    resp = await handle_api(_Req(), env, "/api/settings", "GET")
    assert resp.status == 200
    body = _body(resp)
    assert body["settings"]["voice_engine"] == "realtime"
    assert body["settings"]["voice_model"] == "openai/gpt-realtime-2.1-mini"
    assert body["settings"]["voice"] == "cedar"
    assert {v["id"] for v in body["voices"]} == REALTIME_IDS
    assert all(v["group"] == "realtime" for v in body["voices"])
    assert [m["id"] for m in body["voice_models"]] == [
        "openai/gpt-realtime-2.1-mini",
        "openai/gpt-realtime-2.1",
    ]


@pytest.mark.asyncio
async def test_api_settings_catalog_includes_bangla_when_unlocked():
    env = _Env()
    await _unlock_bangla(env)
    body = _body(await handle_api(_Req(), env, "/api/settings", "GET"))
    bangla = {v["id"] for v in body["voices"] if v["group"] == "bangla"}
    assert bangla == {"bn-IN-Wavenet-A", "bn-IN-Standard-A", "bn-IN-Standard-B"}


@pytest.mark.asyncio
async def test_api_settings_post_engine_and_model():
    env = _Env()
    resp = await _post(
        env,
        {
            "voice_engine": "pipeline",
            "voice_model": "openai/gpt-realtime-2.1-mini",
            "voice": "marin",
        },
    )
    assert resp.status == 200
    settings = _body(resp)["settings"]
    assert settings["voice_engine"] == "pipeline"
    assert settings["voice_model"] == "openai/gpt-realtime-2.1-mini"
    assert settings["voice"] == "marin"
    assert await _stored(env, "voice_engine") == "pipeline"
    assert await _stored(env, "voice_model") == "openai/gpt-realtime-2.1-mini"
    internal = await _internal_settings(env)
    assert internal["voice_engine"] == "pipeline"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["gemini", "", "Realtime-v2", 3])
async def test_api_settings_rejects_bad_engine(bad):
    env = _Env()
    resp = await _post(env, {"voice_engine": bad})
    assert resp.status == 400
    assert "voice_engine" in _body(resp)["detail"]
    assert await _stored(env, "voice_engine") == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["gpt-4o-realtime", "", "openai/gpt-realtime-2"])
async def test_api_settings_rejects_bad_model(bad):
    env = _Env()
    resp = await _post(env, {"voice_model": bad})
    assert resp.status == 400
    assert "voice_model" in _body(resp)["detail"]


@pytest.mark.asyncio
async def test_api_settings_rejects_legacy_voice_on_post():
    env = _Env()
    resp = await _post(env, {"voice": "Alnilam"})
    assert resp.status == 400


@pytest.mark.asyncio
async def test_api_settings_save_rewrites_legacy_voice():
    env = _Env()
    await RuntimeSettingsRepo(D1(env.DB)).set("voice", "Alnilam")
    resp = await _post(env, {"persona_name": "Jake"})
    assert resp.status == 200
    assert _body(resp)["settings"]["voice"] == "cedar"
    assert await _stored(env, "voice") == "cedar"


@pytest.mark.asyncio
async def test_api_settings_rejects_bangla_voice_while_locked():
    env = _Env()
    resp = await _post(env, {"voice": "bn-IN-Wavenet-A"})
    assert resp.status == 400
