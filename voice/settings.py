from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

from api_client import worker_configured, worker_request

DEFAULTS: dict[str, Any] = {
    "persona_name": "Jake",
    "voice": "Charon",
    # "realtime" (Gemini Live / OpenAI speech-to-speech through LiveKit Inference) or
    # "pipeline" (STT -> LLM -> TTS). Bangla always runs the pipeline.
    "voice_engine": "realtime",
    "voice_model": "google/gemini-4-live",
    "language": "en-US",
    "market": "us",
    "timezone": "America/Chicago",
    "time_format": "12h",
    "vad_silence_ms": 400,
    "vad_end_sensitivity": "HIGH",
    "vad_prefix_padding_ms": 200,
}


def env_settings() -> dict[str, Any]:
    out = dict(DEFAULTS)
    out["persona_name"] = os.getenv("AGENT_PERSONA", out["persona_name"])
    out["voice"] = os.getenv("GEMINI_TTS_VOICE", out["voice"])
    out["voice_engine"] = (os.getenv("VOICE_ENGINE") or out["voice_engine"]).strip().lower()
    out["voice_model"] = (os.getenv("VOICE_REALTIME_MODEL") or out["voice_model"]).strip()
    out["language"] = os.getenv("GEMINI_LANGUAGE", out["language"])
    out["market"] = os.getenv("AGENT_MARKET", out["market"]).lower()
    if out["market"] != "bd":
        out["market"] = "us"
    out["timezone"] = os.getenv("AGENT_TIMEZONE", "Asia/Dhaka" if out["market"] == "bd" else "America/Chicago")
    out["time_format"] = "24h" if os.getenv("TIME_FORMAT", out["time_format"]).lower() == "24h" else "12h"
    if os.getenv("VAD_SILENCE_MS"):
        out["vad_silence_ms"] = int(os.getenv("VAD_SILENCE_MS", "400"))
    if os.getenv("VAD_END_SENSITIVITY"):
        out["vad_end_sensitivity"] = os.getenv("VAD_END_SENSITIVITY", "HIGH").upper()
    if os.getenv("VAD_PREFIX_PADDING_MS"):
        out["vad_prefix_padding_ms"] = int(os.getenv("VAD_PREFIX_PADDING_MS", "200"))
    return out


def get_settings() -> dict[str, Any]:
    """Sync fallback used by tests and first-load before the Worker responds."""
    return env_settings()


async def fetch_settings() -> dict[str, Any]:
    if not worker_configured():
        return env_settings()
    try:
        data = await worker_request("GET", "/internal/settings")
        if isinstance(data, dict):
            merged = env_settings()
            merged.update({k: data[k] for k in DEFAULTS if k in data})
            return merged
    except Exception:
        pass
    return env_settings()


async def fetch_prompt_template() -> str | None:
    if not worker_configured():
        return None
    try:
        data = await worker_request("GET", "/internal/prompt")
        template = data.get("template") if isinstance(data, dict) else None
        return str(template) if template else None
    except Exception:
        return None


async def fetch_profile(profile_id: str | None) -> dict[str, Any] | None:
    ident = str(profile_id or "").strip()
    if not ident or not worker_configured():
        return None
    try:
        data = await worker_request("GET", f"/internal/profile?id={quote(ident, safe='')}")
        if isinstance(data, dict) and data.get("id"):
            return data
    except Exception:
        return None
    return None
