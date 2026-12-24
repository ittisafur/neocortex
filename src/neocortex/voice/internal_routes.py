"""Agent-facing `/internal/*` routes — port of sales-agent internal handlers."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import get_db, get_env, json_body, query_model, require_agent
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.scout.compliance import is_removal_request
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.prompt_templates import PromptTemplatesRepo
from neocortex.db.repos.recordings import RecordingsRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.obs import error_text
from neocortex.knowledge.search import search_knowledge
from neocortex.llm.prompts import BANGLA_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT
from neocortex.voice.gates import (
    bangla_lock_message,
    get_gates,
    is_gate_id,
    normalize_market,
    report_gate,
    wants_bangla,
)
from neocortex.voice.phone import to_e164
from neocortex.voice.schemas import (
    AppointmentCheckBody,
    AppointmentCreateBody,
    AppointmentNextBody,
    ErrorLogBody,
    GateReportBody,
    InternalCallBody,
    KnowledgeSearchBody,
    MetricsBody,
    ProfileQuery,
    RecordingUploadBody,
    RedialBody,
)

# How long after a call was placed Jake may still retry it.
REDIAL_WINDOW = timedelta(minutes=15)

SETTING_KEYS = (
    "persona_name",
    "voice",
    "language",
    "market",
    "timezone",
    "time_format",
    "vad_silence_ms",
    "vad_end_sensitivity",
    "vad_prefix_padding_ms",
    "voice_engine",
    "voice_model",
)

# `voice_engine` is the rollback switch for English calls: "realtime" is the
# speech-to-speech model, "pipeline" the classic STT -> LLM -> TTS chain.
# Bangla always runs on the pipeline whatever this says.
VOICE_ENGINES = ("realtime", "pipeline")
DEFAULT_VOICE_ENGINE = "realtime"

VOICE_MODELS = (
    {
        "id": "google/gemini-4-live",
        "label": "Gemini 4 Live — smartest, lowest cost (default)",
        "provider": "google",
    },
    {"id": "google/gemini-3.8-live", "label": "Gemini 3.8 Live", "provider": "google"},
    {
        "id": "google/gemini-3.8-live-extended-thinking",
        "label": "Gemini 3.8 Live Extended Thinking — thinks before answering, slower replies",
        "provider": "google",
    },
    {
        "id": "openai/gpt-realtime-2.1-mini",
        "label": "OpenAI Mini — about 1.4× the cost",
        "provider": "openai",
    },
    {
        "id": "openai/gpt-realtime-2.1",
        "label": "OpenAI Standard — about 4× the cost",
        "provider": "openai",
    },
)
VOICE_MODEL_IDS = tuple(m["id"] for m in VOICE_MODELS)
DEFAULT_VOICE_MODEL = VOICE_MODEL_IDS[0]
_MODEL_PROVIDER = {m["id"]: m["provider"] for m in VOICE_MODELS}

# Speech-to-speech voices (English). `group` lets the UI filter by market,
# `provider` by the selected model: Gemini and OpenAI have their own voices.
GEMINI_VOICES = (
    {"id": "Charon", "label": "Charon — informative male (default)", "group": "realtime", "provider": "google"},
    {"id": "Puck", "label": "Puck — upbeat male", "group": "realtime", "provider": "google"},
    {"id": "Fenrir", "label": "Fenrir — excitable male", "group": "realtime", "provider": "google"},
    {"id": "Orus", "label": "Orus — firm male", "group": "realtime", "provider": "google"},
    {"id": "Alnilam", "label": "Alnilam — firm male", "group": "realtime", "provider": "google"},
    {"id": "Kore", "label": "Kore — firm female", "group": "realtime", "provider": "google"},
    {"id": "Aoede", "label": "Aoede — breezy female", "group": "realtime", "provider": "google"},
    {"id": "Leda", "label": "Leda — youthful female", "group": "realtime", "provider": "google"},
    {"id": "Zephyr", "label": "Zephyr — bright female", "group": "realtime", "provider": "google"},
)
OPENAI_VOICES = (
    {"id": "cedar", "label": "Cedar — warm male (default)", "group": "realtime", "provider": "openai"},
    {"id": "marin", "label": "Marin — warm female", "group": "realtime", "provider": "openai"},
    {"id": "ash", "label": "Ash — clear male", "group": "realtime", "provider": "openai"},
    {"id": "ballad", "label": "Ballad — soft, expressive male", "group": "realtime", "provider": "openai"},
    {"id": "coral", "label": "Coral — bright female", "group": "realtime", "provider": "openai"},
    {"id": "echo", "label": "Echo — calm male", "group": "realtime", "provider": "openai"},
    {"id": "sage", "label": "Sage — gentle female", "group": "realtime", "provider": "openai"},
    {"id": "shimmer", "label": "Shimmer — light female", "group": "realtime", "provider": "openai"},
    {"id": "verse", "label": "Verse — lively male", "group": "realtime", "provider": "openai"},
    {"id": "alloy", "label": "Alloy — neutral", "group": "realtime", "provider": "openai"},
)
REALTIME_VOICES = GEMINI_VOICES + OPENAI_VOICES
BANGLA_VOICES = (
    {"id": "bn-IN-Wavenet-A", "label": "Bangla Wavenet A — female", "group": "bangla"},
    {"id": "bn-IN-Standard-A", "label": "Bangla Standard A — female", "group": "bangla"},
    {"id": "bn-IN-Standard-B", "label": "Bangla Standard B — male", "group": "bangla"},
)
DEFAULT_GEMINI_VOICE = "Charon"
DEFAULT_OPENAI_VOICE = "cedar"
DEFAULT_VOICE = DEFAULT_GEMINI_VOICE
DEFAULT_BANGLA_VOICE = "bn-IN-Wavenet-A"
_PROVIDER_VOICES = {
    "google": {v["id"].lower(): v["id"] for v in GEMINI_VOICES},
    "openai": {v["id"].lower(): v["id"] for v in OPENAI_VOICES},
}
_PROVIDER_DEFAULT_VOICE = {"google": DEFAULT_GEMINI_VOICE, "openai": DEFAULT_OPENAI_VOICE}
_BANGLA_VOICE_IDS = frozenset(v["id"] for v in BANGLA_VOICES)


def normalize_voice_engine(value: Any) -> str:
    raw = str(value or "").strip().lower()
    return raw if raw in VOICE_ENGINES else DEFAULT_VOICE_ENGINE


def normalize_voice_model(value: Any) -> str:
    raw = str(value or "").strip()
    return raw if raw in VOICE_MODEL_IDS else DEFAULT_VOICE_MODEL


def voice_provider(model: Any) -> str:
    """"google" or "openai" for a voice_model (unknown -> the default's)."""
    return _MODEL_PROVIDER[normalize_voice_model(model)]


def normalize_voice(
    voice: Any, language: str | None, market: str | None, model: Any = None
) -> str:
    """Map a stored voice onto the catalog for the active language and model.

    English voices belong to the model's provider: an OpenAI voice on a
    Gemini model becomes Charon, a Gemini voice on an OpenAI model becomes
    cedar. Bangla always uses its own voices.
    Read-side only: the stored row changes only when the user saves.
    """
    raw = str(voice or "").strip()
    if wants_bangla(language, market):
        return raw if raw in _BANGLA_VOICE_IDS else DEFAULT_BANGLA_VOICE
    provider = voice_provider(model)
    return _PROVIDER_VOICES[provider].get(raw.lower(), _PROVIDER_DEFAULT_VOICE[provider])

FINAL_OUTCOMES = frozenset(
    {
        "booked",
        "no_answer",
        "failed",
        "abandoned",
        "disconnected",
        "not_interested",
        "wrong_number",
        "voicemail",
        "callback_requested",
        "operator_dropped",
    }
)

_ROOM_RE = re.compile(r"^(call-|sandbox-)[A-Za-z0-9._-]+$")

_ZONE_ALIASES = {
    "eastern": "America/New_York",
    "et": "America/New_York",
    "america/new_york": "America/New_York",
    "central": "America/Chicago",
    "ct": "America/Chicago",
    "america/chicago": "America/Chicago",
    "mountain": "America/Denver",
    "mt": "America/Denver",
    "america/denver": "America/Denver",
    "pacific": "America/Los_Angeles",
    "pt": "America/Los_Angeles",
    "america/los_angeles": "America/Los_Angeles",
    "bangladesh time": "Asia/Dhaka",
    "asia/dhaka": "Asia/Dhaka",
    "bst": "Asia/Dhaka",
    "bdt": "Asia/Dhaka",
    "dhaka": "Asia/Dhaka",
}


def _fail(detail: str, status: int = 400) -> None:
    raise ApiError(status, {"detail": detail})


def _default_timezone(market: str) -> str:
    return "Asia/Dhaka" if market == "bd" else "America/Chicago"


def _normalize_time_format(value: str | None) -> str:
    return "24h" if str(value or "").lower() == "24h" else "12h"


def _hours_end(market: str) -> int:
    return 21 if market == "bd" else 18


def _resolve_zone(timezone: str | None, market: str) -> str:
    raw = str(timezone or "").strip()
    if not raw:
        return _default_timezone(market)
    mapped = _ZONE_ALIASES.get(raw.lower())
    if mapped:
        return mapped
    return raw if "/" in raw else _default_timezone(market)


def default_settings(env: Any) -> dict[str, Any]:
    market = normalize_market(getattr(env, "AGENT_MARKET", None))
    return {
        "persona_name": getattr(env, "AGENT_PERSONA", None) or "Jake",
        "voice": DEFAULT_VOICE,
        "language": getattr(env, "GEMINI_LANGUAGE", None) or "en-US",
        "market": market,
        "timezone": getattr(env, "AGENT_TIMEZONE", None) or _default_timezone(market),
        "time_format": _normalize_time_format(getattr(env, "TIME_FORMAT", None)),
        "vad_silence_ms": int(getattr(env, "VAD_SILENCE_MS", None) or 400),
        "vad_end_sensitivity": str(
            getattr(env, "VAD_END_SENSITIVITY", None) or "HIGH"
        ).upper(),
        "vad_prefix_padding_ms": int(
            getattr(env, "VAD_PREFIX_PADDING_MS", None) or 200
        ),
        "voice_engine": DEFAULT_VOICE_ENGINE,
        "voice_model": DEFAULT_VOICE_MODEL,
    }


async def get_settings(db: Any, env: Any) -> dict[str, Any]:
    merged = default_settings(env)
    rows = await RuntimeSettingsRepo(db).list()
    for row in rows:
        key = row.get("key")
        value = row.get("value")
        if key not in SETTING_KEYS:
            continue
        if key in ("vad_silence_ms", "vad_prefix_padding_ms"):
            merged[key] = int(value)
        elif key == "vad_end_sensitivity":
            merged[key] = str(value).upper()
        elif key == "market":
            merged[key] = normalize_market(str(value))
        elif key == "time_format":
            merged[key] = _normalize_time_format(str(value))
        elif key == "voice_engine":
            merged[key] = normalize_voice_engine(value)
        elif key == "voice_model":
            merged[key] = normalize_voice_model(value)
        else:
            merged[key] = str(value)
    if not merged["timezone"]:
        merged["timezone"] = _default_timezone(merged["market"])
    merged["voice"] = normalize_voice(
        merged["voice"], merged["language"], merged["market"], merged["voice_model"]
    )
    return merged


async def coerce_unlocked_settings(env: Any, settings: dict[str, Any]) -> dict[str, Any]:
    from neocortex.db.session import Database

    state = await get_gates(Database(env.DB))
    if state["bangla_unlocked"] or not wants_bangla(
        settings.get("language"), settings.get("market")
    ):
        return settings
    return {
        **settings,
        "language": "en-US",
        "market": "us",
        "timezone": _default_timezone("us"),
        "voice": normalize_voice(
            settings.get("voice"), "en-US", "us", settings.get("voice_model")
        ),
    }


def _prompt_template_for(language: str | None) -> str:
    return (
        BANGLA_SYSTEM_PROMPT
        if str(language or "").lower().startswith("bn")
        else DEFAULT_SYSTEM_PROMPT
    )


def _template_body_ok(body: str) -> bool:
    return (
        "{timezone_ask}" in body
        and "search_company_knowledge" in body
        and "{company_facts}" in body
        and "Seller line" in body
        and "Never exceed 25 words" not in body
        and "Silence ~5s" not in body
        and "The system speaks the opening" not in body
    )


async def get_prompt_template(db: Any, language: str | None) -> str:
    expected = _prompt_template_for(language)
    template_id = "bn-IN" if str(language or "").lower().startswith("bn") else "default"
    repo = PromptTemplatesRepo(db)
    row = await repo.get(template_id)
    body = str(row["body"]) if row and row.get("body") else ""
    stale_speech = "HOW YOU SOUND" in expected and "HOW YOU SOUND" not in body
    if body and _template_body_ok(body) and not stale_speech:
        return body
    await repo.upsert(template_id, expected)
    return expected


def agent_recording_key(room: str, kind: str, ext: str = "wav") -> str:
    suffix = "ogg" if ext == "ogg" else "wav"
    return f"calls/{room}/{kind}.{suffix}"


async def next_available(
    db: Any,
    date: str,
    time: str,
    *,
    timezone: str | None = None,
    market: str | None = None,
) -> str:
    mkt = normalize_market(market)
    zone_name = _resolve_zone(timezone, mkt)
    end_hour = _hours_end(mkt)
    try:
        zone = ZoneInfo(zone_name)
    except Exception:
        zone = ZoneInfo("UTC")
    try:
        cursor = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(
            tzinfo=zone
        )
    except ValueError:
        cursor = datetime.now(zone).replace(minute=0, second=0, microsecond=0)
    repo = AppointmentsRepo(db)
    for _ in range(7 * 24):
        cursor += timedelta(hours=1)
        local = cursor.astimezone(zone)
        if local.hour < 9 or local.hour >= end_hour:
            continue
        day = local.strftime("%Y-%m-%d")
        hhmm = local.strftime("%H:%M")
        if await repo.check_slot(day, hhmm):
            return f"{day} at {hhmm}"
    return "no open slots found in the next 7 days"


router = domain_router(errors=ErrorStyle(shape="detail"), auth=require_agent)

_CATCH_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


async def _recordings_bound(request: Request) -> None:
    if getattr(get_env(request), "RECORDINGS", None) is None:
        _fail("R2 recordings bucket is not bound", 503)


async def _redial_dispatch_available() -> None:
    try:
        from neocortex.scout.compliance import CallBlockedError as _CallBlockedError
        from neocortex.voice.dispatch import dispatch_outbound_call as _dispatch
    except ImportError:
        _fail("use /api/call via LiveKit dispatch module", 501)
    _ = (_CallBlockedError, _dispatch)


@router.get("/internal/settings")
async def internal_settings(
    request: Request, db: Any = Depends(get_db)
) -> Response:
    env = get_env(request)
    settings = await coerce_unlocked_settings(env, await get_settings(db, env))
    return json_response(settings)


@router.get("/internal/prompt")
async def internal_prompt(
    request: Request, db: Any = Depends(get_db)
) -> Response:
    env = get_env(request)
    settings = await coerce_unlocked_settings(env, await get_settings(db, env))
    template = await get_prompt_template(db, settings.get("language"))
    return json_response({"template": template})


@router.get("/internal/profile")
async def internal_profile(
    query: ProfileQuery = query_model(ProfileQuery),
    db: Any = Depends(get_db),
) -> Response:
    profile_id = query.id
    if not profile_id:
        _fail("id is required")
    profile = await ProfilesRepo(db).get(profile_id)
    if not profile:
        _fail("unknown company profile", 404)
    return json_response(profile)


@router.post("/internal/knowledge/search")
async def internal_knowledge_search(
    request: Request,
    body: KnowledgeSearchBody = json_body(KnowledgeSearchBody),
) -> Response:
    result = await search_knowledge(get_env(request), body.profile_id, body.question)
    return json_response({"text": result.get("snippets") or ""})


@router.post("/internal/gates")
async def internal_gates(
    body: GateReportBody = json_body(GateReportBody),
    db: Any = Depends(get_db),
) -> Response:
    result = await report_gate(db, body.gate, body.room, bool(body.jake_voiced))
    if not result["ok"]:
        _fail(result.get("detail") or "gate not passed", 400)
    return json_response({"ok": True, **result["state"]})


@router.post("/internal/metrics")
async def internal_metrics(
    body: MetricsBody = json_body(MetricsBody),
    db: Any = Depends(get_db),
) -> Response:
    await LatencyMetricsRepo(db).create(
        type=body.type,
        reply_gap_ms=float(body.reply_gap_ms or 0),
        speech_ms=float(body.speech_ms or 0),
        completion_tokens=int(body.completion_tokens or 0),
        prompt_tokens=int(body.prompt_tokens or 0),
    )
    return json_response({"ok": True})


@router.post("/internal/appointments")
async def internal_appointments(
    body: AppointmentCreateBody = json_body(AppointmentCreateBody),
    db: Any = Depends(get_db),
) -> Response:
    created = await AppointmentsRepo(db).create(
        name=body.name,
        phone=body.phone,
        date=body.date,
        time=body.time,
        service=body.service,
        tz=body.timezone,
    )
    return json_response({"booking_id": str(created["id"])[:8].upper()})


@router.post("/internal/appointments/check")
async def internal_appointments_check(
    body: AppointmentCheckBody = json_body(AppointmentCheckBody),
    db: Any = Depends(get_db),
) -> Response:
    available = await AppointmentsRepo(db).check_slot(body.date, body.time)
    return json_response({"available": available})


@router.post("/internal/appointments/next")
async def internal_appointments_next(
    request: Request,
    body: AppointmentNextBody = json_body(AppointmentNextBody),
    db: Any = Depends(get_db),
) -> Response:
    settings = await get_settings(db, get_env(request))
    nxt = await next_available(
        db,
        body.date,
        body.time,
        timezone=body.timezone or settings.get("timezone"),
        market=body.market or settings.get("market"),
    )
    return json_response({"next": nxt})


@router.post("/internal/calls")
async def internal_calls(
    body: InternalCallBody = json_body(InternalCallBody),
    db: Any = Depends(get_db),
) -> Response:
    phone_number = body.phone_number
    outcome = body.outcome
    reason = body.reason
    room = body.room
    # Stop calling me must stick: a removal request becomes a suppression.
    if is_removal_request(outcome, reason):
        parsed_number = to_e164(phone_number)
        if parsed_number["ok"]:
            await SuppressionsRepo(db).add(
                "phone",
                parsed_number["phone"],
                reason="requested removal on call",
                source=f"call:{room}",
            )
    await CallLogsRepo(db).complete_by_room(
        room,
        phone_number=phone_number,
        lead_name=body.lead_name,
        outcome=outcome,
        reason=reason,
        duration_seconds=int(body.duration_seconds or 0),
        transcript=body.transcript,
    )
    if outcome in FINAL_OUTCOMES:
        tasks = CallTasksRepo(db)
        call_task_id = body.call_task_id.strip()
        task = await tasks.get(call_task_id) if call_task_id else None
        # Prefer the exact task the agent was given over a phone match.
        if task is None:
            task = await tasks.find_by_phone(phone_number)
        if task:
            await tasks.update(
                task["id"],
                status="done",
                outcome=outcome,
                room=room or task.get("room") or "",
            )
    return json_response({"ok": True})


@router.post("/internal/errors")
async def internal_errors(
    body: ErrorLogBody = json_body(ErrorLogBody),
    db: Any = Depends(get_db),
) -> Response:
    await ErrorLogsRepo(db).create(
        source=body.source,
        message=body.message,
        detail=body.detail,
        level=str(body.level or "error"),
    )
    return json_response({"ok": True})


@router.post("/internal/recordings")
async def internal_recordings(
    request: Request,
    _: None = Depends(_recordings_bound),
    body: RecordingUploadBody = json_body(RecordingUploadBody),
    db: Any = Depends(get_db),
) -> Response:
    recordings = getattr(get_env(request), "RECORDINGS", None)
    room = body.room
    kind = body.kind if body.kind in ("jake", "lead", "mix") else ""
    b64 = body.data_base64
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception:
        _fail("invalid base64")
    if not raw:
        _fail("empty recording")
    content_type = (
        "audio/ogg" if body.content_type == "audio/ogg" else "audio/wav"
    )
    key = agent_recording_key(
        room, kind, "ogg" if content_type == "audio/ogg" else "wav"
    )
    try:
        await recordings.put(
            key, raw, httpMetadata={"contentType": content_type}
        )
    except TypeError:
        await recordings.put(key, raw)
    try:
        await RecordingsRepo(db).create(
            room=room,
            phone=body.phone,
            kind=kind,
            r2_key=key,
        )
    except Exception:
        pass
    return json_response({"ok": True, "key": key, "bytes": len(raw)})


@router.post("/internal/redial")
async def internal_redial(
    request: Request,
    _: None = Depends(_redial_dispatch_available),
    body: RedialBody = json_body(RedialBody),
    db: Any = Depends(get_db),
) -> Response:
    from neocortex.scout.compliance import CallBlockedError
    from neocortex.voice.dispatch import dispatch_outbound_call

    raw = body.model_dump()
    parsed = to_e164(body.phone)
    phone = parsed["phone"]
    attempt = max(1, int(body.attempt or 1))
    if attempt > 3:
        _fail("Max redial attempts reached", 409)
    if wants_bangla(body.language, body.market):
        state = await get_gates(db)
        if not state["bangla_unlocked"]:
            _fail(
                bangla_lock_message(state)
                or "Bangla is locked until English hello and booking pass.",
                403,
            )
    try:
        # Jake retries seconds after a missed call. That call already passed the
        # gate (perhaps because a staff member placed it), so its retry does too.
        # The do-not-call list is still checked.
        since = datetime.now(timezone.utc) - REDIAL_WINDOW
        is_retry = attempt > 1 and await CallLogsRepo(db).called_since(
            phone, since.isoformat()
        )
        result = await dispatch_outbound_call(
            get_env(request),
            {**raw, "phone": phone, "attempt": attempt},
            staff_call=is_retry,
            placed_by="retry" if is_retry else "",
        )
        return json_response(result)
    except CallBlockedError as err:
        _fail(error_text(err), 403)
    except Exception as err:
        msg = error_text(err)
        if "company profile" in msg or "company_profile_id" in msg:
            _fail(msg)
        if "not configured" in msg.lower() or "credential" in msg.lower():
            _fail(msg, 503)
        _fail(f"Redial failed: {msg}", 500)


@router.api_route("/internal/{full_path:path}", methods=_CATCH_ALL_METHODS)
async def internal_not_found(full_path: str) -> Response:
    _fail("Not found", 404)
