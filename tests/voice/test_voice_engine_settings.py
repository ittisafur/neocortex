"""`voice_engine` / `voice_model` / voice catalog in the runtime settings.

Covers the contract the LiveKit agent reads from `GET /internal/settings`
and the operator `GET/POST /api/settings` validation.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call
from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.voice.gates import report_gate
from neocortex.voice.internal_routes import (
    DEFAULT_VOICE,
    DEFAULT_VOICE_ENGINE,
    DEFAULT_VOICE_MODEL,
    normalize_voice,
    normalize_voice_engine,
    normalize_voice_model,
    voice_provider,
)
handle_internal = call
handle_api = call

TOKEN = "agent-secret"
GEMINI = "google/gemini-4-live"
MINI = "openai/gpt-realtime-2.1-mini"
MODEL_IDS = [
    "google/gemini-4-live",
    "google/gemini-3.8-live",
    "google/gemini-3.8-live-extended-thinking",
    "openai/gpt-realtime-2.1-mini",
    "openai/gpt-realtime-2.1",
]
GEMINI_IDS = {"Charon", "Puck", "Fenrir", "Orus", "Alnilam", "Kore", "Aoede", "Leda", "Zephyr"}
OPENAI_IDS = {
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
    return await RuntimeSettingsRepo(Database(env.DB)).get(key)


async def _unlock_bangla(env: _Env) -> None:
    db = Database(env.DB)
    assert (await report_gate(db, "en_hello", "call-1-1", True))["ok"]
    assert (await report_gate(db, "en_booking", "call-1-2", True))["ok"]


# --- pure normalizers ----------------------------------------------------


def test_defaults():
    assert DEFAULT_VOICE_ENGINE == "realtime"
    assert DEFAULT_VOICE_MODEL == GEMINI
    assert DEFAULT_VOICE == "Charon"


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


@pytest.mark.parametrize("model", MODEL_IDS)
def test_normalize_voice_model_keeps_known(model):
    assert normalize_voice_model(model) == model


@pytest.mark.parametrize("bad", ["gpt-4o", None, "", "google/gemini-live", "openai/gpt-realtime-2"])
def test_normalize_voice_model_falls_back_to_gemini(bad):
    assert normalize_voice_model(bad) == GEMINI


def test_voice_provider():
    assert voice_provider("google/gemini-3.8-live-extended-thinking") == "google"
    assert voice_provider("openai/gpt-realtime-2.1") == "openai"
    assert voice_provider(None) == "google"


@pytest.mark.parametrize("other", ["cedar", "marin", "bn-IN-Wavenet-A", "", None])
def test_openai_voice_on_gemini_maps_to_charon(other):
    assert normalize_voice(other, "en-US", "us", GEMINI) == "Charon"
    assert normalize_voice(other, "en-US", "us") == "Charon"  # default model is Gemini


@pytest.mark.parametrize("other", ["Alnilam", "Puck", "Charon", "bn-IN-Wavenet-A", "", None])
def test_gemini_voice_on_openai_maps_to_cedar(other):
    assert normalize_voice(other, "en-US", "us", MINI) == "cedar"
    assert normalize_voice(other, "en-US", "us", "openai/gpt-realtime-2.1") == "cedar"


@pytest.mark.parametrize("voice", sorted(GEMINI_IDS))
def test_gemini_voices_kept_on_gemini(voice):
    for model in MODEL_IDS[:3]:
        assert normalize_voice(voice, "en-US", "us", model) == voice
    assert normalize_voice(voice.lower(), "en-US", "us", GEMINI) == voice


def test_legacy_alnilam_is_a_gemini_voice():
    assert normalize_voice("Alnilam", "en-US", "us", GEMINI) == "Alnilam"


@pytest.mark.parametrize("voice", sorted(OPENAI_IDS))
def test_openai_voices_kept_on_openai(voice):
    assert normalize_voice(voice, "en-US", "us", MINI) == voice


def test_bangla_voice_kept_for_bangla_market():
    assert normalize_voice("bn-IN-Standard-B", "bn-IN", "bd") == "bn-IN-Standard-B"
    assert normalize_voice("cedar", "en-US", "bd", MINI) == "bn-IN-Wavenet-A"
    assert normalize_voice("Alnilam", "bn-IN", "us", GEMINI) == "bn-IN-Wavenet-A"


def test_bangla_voice_not_used_for_english():
    assert normalize_voice("bn-IN-Wavenet-A", "en-US", "us", MINI) == "cedar"
    assert normalize_voice("bn-IN-Wavenet-A", "en-US", "us", GEMINI) == "Charon"


# --- GET /internal/settings -----------------------------------------------


@pytest.mark.asyncio
async def test_internal_settings_defaults():
    env = _Env()
    body = await _internal_settings(env)
    assert body["voice_engine"] == "realtime"
    assert body["voice_model"] == GEMINI
    assert body["voice"] == "Charon"


@pytest.mark.asyncio
async def test_internal_settings_keeps_legacy_alnilam_on_gemini():
    env = _Env()
    await RuntimeSettingsRepo(Database(env.DB)).set("voice", "Alnilam")
    body = await _internal_settings(env)
    assert body["voice_model"] == GEMINI
    assert body["voice"] == "Alnilam"
    assert await _stored(env, "voice") == "Alnilam"


@pytest.mark.asyncio
async def test_internal_settings_maps_voice_to_model_provider_without_rewriting_row():
    env = _Env()
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("voice", "cedar")
    assert (await _internal_settings(env))["voice"] == "Charon"
    await repo.set("voice_model", MINI)
    await repo.set("voice", "Alnilam")
    body = await _internal_settings(env)
    assert body["voice_model"] == MINI
    assert body["voice"] == "cedar"
    assert await _stored(env, "voice") == "Alnilam"


@pytest.mark.asyncio
async def test_internal_settings_reads_stored_engine_and_model():
    env = _Env()
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("voice_engine", "pipeline")
    await repo.set("voice_model", MINI)
    await repo.set("voice", "marin")
    body = await _internal_settings(env)
    assert body["voice_engine"] == "pipeline"
    assert body["voice_model"] == MINI
    assert body["voice"] == "marin"


@pytest.mark.asyncio
async def test_internal_settings_reads_stored_gemini_model():
    env = _Env()
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("voice_model", "google/gemini-3.8-live-extended-thinking")
    await repo.set("voice", "Puck")
    body = await _internal_settings(env)
    assert body["voice_model"] == "google/gemini-3.8-live-extended-thinking"
    assert body["voice"] == "Puck"


@pytest.mark.asyncio
async def test_internal_settings_garbage_stored_values_fall_back():
    env = _Env()
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("voice_engine", "bogus")
    await repo.set("voice_model", "bogus")
    body = await _internal_settings(env)
    assert body["voice_engine"] == "realtime"
    assert body["voice_model"] == GEMINI


@pytest.mark.asyncio
async def test_internal_settings_keeps_bangla_voice_when_unlocked():
    env = _Env()
    await _unlock_bangla(env)
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("market", "bd")
    await repo.set("language", "bn-IN")
    await repo.set("voice", "bn-IN-Standard-B")
    body = await _internal_settings(env)
    assert body["market"] == "bd"
    assert body["voice"] == "bn-IN-Standard-B"


@pytest.mark.asyncio
async def test_internal_settings_locked_bangla_coerces_to_model_voice():
    env = _Env()
    repo = RuntimeSettingsRepo(Database(env.DB))
    await repo.set("market", "bd")
    await repo.set("language", "bn-IN")
    await repo.set("voice", "bn-IN-Standard-B")
    body = await _internal_settings(env)
    assert body["market"] == "us"
    assert body["voice"] == "Charon"
    await repo.set("voice_model", MINI)
    assert (await _internal_settings(env))["voice"] == "cedar"


# --- GET/POST /api/settings ----------------------------------------------


@pytest.mark.asyncio
async def test_api_settings_get_exposes_catalog():
    env = _Env()
    resp = await handle_api(_Req(), env, "/api/settings", "GET")
    assert resp.status == 200
    body = _body(resp)
    assert body["settings"]["voice_engine"] == "realtime"
    assert body["settings"]["voice_model"] == GEMINI
    assert body["settings"]["voice"] == "Charon"
    voices = body["voices"]
    assert all(v["group"] == "realtime" for v in voices)
    assert {v["id"] for v in voices if v["provider"] == "google"} == GEMINI_IDS
    assert {v["id"] for v in voices if v["provider"] == "openai"} == OPENAI_IDS
    assert len(voices) == len(GEMINI_IDS) + len(OPENAI_IDS)
    assert voices[0]["id"] == "Charon"  # first Gemini voice is the default
    models = body["voice_models"]
    assert [m["id"] for m in models] == MODEL_IDS
    assert [m["provider"] for m in models] == ["google"] * 3 + ["openai"] * 2
    labels = {m["id"]: m["label"] for m in models}
    assert "smartest, lowest cost" in labels[GEMINI]
    assert "slower replies" in labels["google/gemini-3.8-live-extended-thinking"]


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
            "voice_model": MINI,
            "voice": "marin",
        },
    )
    assert resp.status == 200
    settings = _body(resp)["settings"]
    assert settings["voice_engine"] == "pipeline"
    assert settings["voice_model"] == MINI
    assert settings["voice"] == "marin"
    assert await _stored(env, "voice_engine") == "pipeline"
    assert await _stored(env, "voice_model") == MINI
    internal = await _internal_settings(env)
    assert internal["voice_engine"] == "pipeline"


@pytest.mark.asyncio
@pytest.mark.parametrize("model", MODEL_IDS[:3])
async def test_api_settings_post_gemini_models(model):
    env = _Env()
    resp = await _post(env, {"voice_model": model, "voice": "Fenrir"})
    assert resp.status == 200
    settings = _body(resp)["settings"]
    assert settings["voice_model"] == model
    assert settings["voice"] == "Fenrir"
    assert await _stored(env, "voice_model") == model
    assert await _stored(env, "voice") == "Fenrir"


@pytest.mark.asyncio
async def test_api_settings_post_maps_voice_across_providers():
    env = _Env()
    resp = await _post(env, {"voice_model": GEMINI, "voice": "marin"})
    assert _body(resp)["settings"]["voice"] == "Charon"
    resp = await _post(env, {"voice_model": MINI, "voice": "Puck"})
    assert _body(resp)["settings"]["voice"] == "cedar"
    assert await _stored(env, "voice") == "cedar"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["gemini", "", "Realtime-v2", 3])
async def test_api_settings_rejects_bad_engine(bad):
    env = _Env()
    resp = await _post(env, {"voice_engine": bad})
    assert resp.status == 400
    assert "voice_engine" in _body(resp)["detail"]
    assert await _stored(env, "voice_engine") == ""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad", ["gpt-4o-realtime", "", "openai/gpt-realtime-2", "google/gemini-live", "gemini-4-live"]
)
async def test_api_settings_rejects_bad_model(bad):
    env = _Env()
    resp = await _post(env, {"voice_model": bad})
    assert resp.status == 400
    assert "voice_model" in _body(resp)["detail"]


@pytest.mark.asyncio
async def test_api_settings_rejects_unknown_voice_on_post():
    env = _Env()
    resp = await _post(env, {"voice": "Bogus"})
    assert resp.status == 400


@pytest.mark.asyncio
async def test_api_settings_accepts_alnilam_on_post():
    env = _Env()
    resp = await _post(env, {"voice": "Alnilam"})
    assert resp.status == 200
    assert _body(resp)["settings"]["voice"] == "Alnilam"


@pytest.mark.asyncio
async def test_api_settings_save_rewrites_mismatched_voice():
    env = _Env()
    await RuntimeSettingsRepo(Database(env.DB)).set("voice", "cedar")
    resp = await _post(env, {"persona_name": "Jake"})
    assert resp.status == 200
    assert _body(resp)["settings"]["voice"] == "Charon"
    assert await _stored(env, "voice") == "Charon"


@pytest.mark.asyncio
async def test_api_settings_rejects_bangla_voice_while_locked():
    env = _Env()
    resp = await _post(env, {"voice": "bn-IN-Wavenet-A"})
    assert resp.status == 400
