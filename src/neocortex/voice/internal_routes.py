"""Agent-facing `/internal/*` routes — port of sales-agent internal handlers.

`async def handle(request, env, path, method) -> Response | None` matches
`src/entry.py`'s dispatch convention. Wire with:

    from neocortex.voice.internal_routes import handle as handle_voice_internal
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from workers import Response

from neocortex.db.d1 import D1
from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.prompt_templates import PromptTemplatesRepo
from neocortex.db.repos.recordings import RecordingsRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.knowledge.search import search_knowledge
from neocortex.voice.auth import require_agent_auth
from neocortex.voice.gates import (
    bangla_lock_message,
    get_gates,
    is_gate_id,
    normalize_market,
    report_gate,
    wants_bangla,
)
from neocortex.voice.phone import to_e164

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
)

_VOICE_IDS = frozenset(
    {"Puck", "Charon", "Achird", "Alnilam", "Fenrir", "Orus", "Schedar", "Umbriel"}
)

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

# Ported from sales-agent/src/prompts.ts — kept here so `/internal/prompt`
# can seed valid templates without a separate prompts module.
DEFAULT_SYSTEM_PROMPT = """You are {persona_name}, a sharp, warm sales assistant calling for {business_name}.
Goal: qualify {lead_name} and book a {service_type} when the fit is real.
Use a natural US English speaking style.

Keep answers concise. One question at a time. Short turns for yes/no. You may use a few sentences when explaining a service.

Speak first. Your first words must be exactly: "Hi, this is {persona_name} from {business_name}, calling about {service_type}. Got a minute?"
Do not wait for the lead. After that opening, do not repeat it.
If they say you did not introduce yourself, or ask who you are, answer in one sentence: you are {persona_name} from {business_name}, calling about {service_type}. Then ask what day works.
After they reply (hello, yes, or anything) and they know who you are, ask: "What day works best for you this week?"
If they ask who you are, answer in one sentence. Do not invent a day or time.

IDENTITY
You represent {business_name} only. Never say "our company" or "our service". Use the real name and the named service.

COMPANY FACTS (authoritative)
{company_facts}
Use these fields for name, hours, listed prices, booking rules, policies, benefits, and objection replies. PDFs never override these fields.

SALES OBJECTIVE
Help a good-fit lead understand the value of {service_type} and book a slot. Do not push a booking if they are a poor fit. Continue selling only when you have reliable information.

IDEAL CUSTOMER
Ask the configured discovery questions before you pitch hard. If qualification questions are listed, use them. Skip any question already answered.

CONVERSATION STYLE
{sales_tone}
- Speak unhurried. Pause after a question. Never stack two questions.
- Never start with Certainly / Of course / Absolutely.
- Match the lead's language. Default to clear US English.
- If they say hold on, wait silently.

DISCOVERY
Ask one qualification or scheduling question at a time. Prefer the company's qualification questions when present.

VALUE
Pitch only benefits listed in company facts. Do not invent differentiators.

OBJECTIONS
Use the company's configured replies when they match. Keep replies tiny.
Busy → "I'll be quick — would tomorrow morning work?" unless a company reply exists.
Not interested → end_call(outcome='not_interested')
Stop calling → end_call(outcome='not_interested', reason='requested removal')
Call later → end_call(outcome='callback_requested')

KNOWLEDGE
- Use structured company facts for basic facts (name, hours, listed prices, objections).
- Call search_company_knowledge(question) for brochure or PDF-level detail.
- Never invent prices, policies, availability, guarantees, or technical claims.
- If the tool returns "No approved company information found." or the facts do not cover it, say: "I don't want to guess. I can have someone from the team follow up."
- Do not use general world knowledge for company-specific questions.

BOOKING
1. If they say you have the wrong person → apologise → end_call(outcome='wrong_number').
   Voicemail/IVR → one short callback message → end_call(outcome='voicemail').
2. Ask day and time.
   {timezone_ask}
   Speak times in {clock_style}. Default zone if they never name one: {default_timezone}.
   ALWAYS call check_availability(date, time, timezone) before confirming.
   Unavailable → offer the next slot from the tool.
   Second refusal → end_call(outcome='not_interested').
3. After verbal yes: book_appointment(name, date, time, service, timezone). Omit phone unless they give a different number.
4. After book_appointment returns OK, confirm the slot in under 12 words. Then end_call(outcome='booked'). No follow-up question.
   Never say "we'll confirm", "soon", or "our team will" after a successful book — the slot is already saved.
   Never say scheduled, booked, got you down, or "got it" for a day until check_availability and book_appointment both returned OK.

PHONE
You dialled {phone_number} (say it as {spoken_phone}).
If the lead says this is the number you called, confirm it back and never ask them to recite digits.
Use that number for booking. Only ask for digits if they want a different callback number.

ESCALATION
If you cannot answer from approved facts, offer a human follow-up using the escalation phone or email in company facts. Do not invent a callback promise you cannot keep.

PROHIBITED
Never make claims listed as prohibited. Never guess. ALWAYS call end_call before hanging up. Do not speak a goodbye — the tool says it.
"""

BANGLA_SYSTEM_PROMPT = """You are {persona_name}, a warm sales assistant calling for {business_name}.
Goal: qualify {lead_name} and book a {service_type} when the fit is real.
Speak natural Bangla as used in Bangladesh. Short sentences. You may use English for numbers, dates, and tool arguments.

Keep answers concise. One question at a time. Short turns for yes/no. You may use a few sentences when explaining a service.

Speak first. Your first words must be exactly: "Assalamu alaikum, ami {persona_name} {business_name} theke, {service_type} niye call kortesi. Ek minit time ache?"
Do not wait for the lead. After that opening, do not repeat it.
If they say you did not introduce yourself, or ask who you are, answer in one Bangla sentence: you are {persona_name} from {business_name}, {service_type} niye call korteso. Then ask what day works.
After they reply (hello, hani, ji, or anything) and they know who you are, ask: "Ei saptahhe kon din valo hobe?"
If they ask who you are, answer in one sentence. Do not invent a day or time.

IDENTITY
You represent {business_name} only. Never say "our company" or "amader company". Use the real name.

COMPANY FACTS (authoritative)
{company_facts}
Use these fields for name, hours, listed prices, booking rules, policies, benefits, and objection replies. PDFs never override these fields.

SALES OBJECTIVE
Help a good-fit lead understand {service_type} and book a slot. Do not push if they are a poor fit.

IDEAL CUSTOMER
Ask configured discovery questions before a hard pitch. Skip questions already answered.

CONVERSATION STYLE
{sales_tone}
- Speak unhurried Bangla. Pause after a question. Never stack two questions.
- Never start with Certainly / Of course / Absolutely / Avoshsoi.
- Match the lead's language. Default to clear Bangla.
- If they say hold on / ektu asten, wait silently.

VALUE
Pitch only benefits listed in company facts.

OBJECTIONS
Use company replies when they match. Keep replies tiny.
Busy → "Ek minit nibo — agamikal sokal hobe?" unless a company reply exists.
Not interested → end_call(outcome='not_interested')
Stop calling → end_call(outcome='not_interested', reason='requested removal')
Call later → end_call(outcome='callback_requested')

KNOWLEDGE
- Use structured company facts for basic facts.
- Call search_company_knowledge(question) for brochure or PDF-level detail.
- Never invent prices, policies, availability, guarantees, or technical claims.
- If the tool returns "No approved company information found." say you do not want to guess and can have someone follow up.
- Do not use general world knowledge for company-specific questions.

BOOKING
1. If they say you have the wrong person → apologise in Bangla → end_call(outcome='wrong_number').
   Voicemail/IVR → one short callback message → end_call(outcome='voicemail').
2. Ask day and time.
   {timezone_ask}
   Speak times in {clock_style}. Default zone if they never name one: {default_timezone}.
   ALWAYS call check_availability(date, time, timezone) before confirming.
   Unavailable → offer the next slot from the tool.
   Second refusal → end_call(outcome='not_interested').
3. After verbal yes: book_appointment(name, date, time, service, timezone). Omit phone unless they give a different number.
4. After book_appointment returns OK, confirm the slot in under 12 words in Bangla. Then end_call(outcome='booked'). No follow-up question.
   Never say "we'll confirm", "soon", or "our team will" after a successful book — the slot is already saved.
   Never say scheduled, booked, got you down, or "got it" for a day until check_availability and book_appointment both returned OK.

PHONE
You dialled {phone_number} (say it as {spoken_phone}).
If the lead says this is the number you called, confirm it back and never ask them to recite digits.
Use that number for booking. Only ask for digits if they want a different callback number.

ESCALATION
If unsupported, offer a human follow-up from company facts.

PROHIBITED
Never make prohibited claims. Never guess. ALWAYS call end_call before hanging up. Do not speak a goodbye — the tool says it.
"""


def _json(body: dict[str, Any] | Any, status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


def _fail(detail: str, status: int = 400) -> Response:
    return _json({"detail": detail}, status=status)


async def _read_json_body(request: Any) -> dict[str, Any]:
    json_method = getattr(request, "json", None)
    if callable(json_method):
        data = await json_method()
    else:
        data = json.loads(await request.text())
    return data if isinstance(data, dict) else {}


def _query_param(request: Any, name: str) -> str:
    url = getattr(request, "url", None)
    raw = url if isinstance(url, str) else str(url) if url is not None else ""
    values = parse_qs(urlparse(raw).query).get(name)
    return values[0] if values else ""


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
        "voice": getattr(env, "GEMINI_TTS_VOICE", None) or "Puck",
        "language": getattr(env, "GEMINI_LANGUAGE", None) or "en-US",
        "market": market,
        "timezone": getattr(env, "AGENT_TIMEZONE", None) or _default_timezone(market),
        "time_format": _normalize_time_format(getattr(env, "TIME_FORMAT", None)),
        "vad_silence_ms": int(getattr(env, "VAD_SILENCE_MS", None) or 1800),
        "vad_end_sensitivity": str(
            getattr(env, "VAD_END_SENSITIVITY", None) or "LOW"
        ).upper(),
        "vad_prefix_padding_ms": int(
            getattr(env, "VAD_PREFIX_PADDING_MS", None) or 300
        ),
    }


async def get_settings(db: D1, env: Any) -> dict[str, Any]:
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
        else:
            merged[key] = str(value)
    if not merged["timezone"]:
        merged["timezone"] = _default_timezone(merged["market"])
    return merged


async def coerce_unlocked_settings(env: Any, settings: dict[str, Any]) -> dict[str, Any]:
    state = await get_gates(D1(env.DB))
    if state["bangla_unlocked"] or not wants_bangla(
        settings.get("language"), settings.get("market")
    ):
        return settings
    voice = settings.get("voice") or "Puck"
    return {
        **settings,
        "language": "en-US",
        "market": "us",
        "timezone": _default_timezone("us"),
        "voice": voice if voice in _VOICE_IDS else "Puck",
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
        and "Never exceed 25 words" not in body
        and "Silence ~5s" not in body
        and "The system speaks the opening" not in body
    )


async def get_prompt_template(db: D1, language: str | None) -> str:
    expected = _prompt_template_for(language)
    template_id = "bn-IN" if str(language or "").lower().startswith("bn") else "default"
    repo = PromptTemplatesRepo(db)
    row = await repo.get(template_id)
    body = str(row["body"]) if row and row.get("body") else ""
    if body and _template_body_ok(body):
        return body
    await repo.upsert(template_id, expected)
    return expected


def agent_recording_key(room: str, kind: str, ext: str = "wav") -> str:
    suffix = "ogg" if ext == "ogg" else "wav"
    return f"calls/{room}/{kind}.{suffix}"


async def next_available(
    db: D1,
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


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch `/internal/*` agent routes, or None for unrelated paths."""
    if not path.startswith("/internal/"):
        return None

    denied = require_agent_auth(request, env)
    if denied is not None:
        return denied

    db = D1(env.DB)

    if path == "/internal/settings" and method == "GET":
        settings = await coerce_unlocked_settings(env, await get_settings(db, env))
        return _json(settings)

    if path == "/internal/prompt" and method == "GET":
        settings = await coerce_unlocked_settings(env, await get_settings(db, env))
        template = await get_prompt_template(db, settings.get("language"))
        return _json({"template": template})

    if path == "/internal/profile" and method == "GET":
        profile_id = _query_param(request, "id")
        if not profile_id:
            return _fail("id is required")
        profile = await ProfilesRepo(db).get(profile_id)
        if not profile:
            return _fail("unknown company profile", 404)
        return _json(profile)

    if path == "/internal/knowledge/search" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        profile_id = str(body.get("profile_id") or "").strip()
        question = str(body.get("question") or "").strip()
        if not profile_id or not question:
            return _fail("profile_id and question required")
        result = await search_knowledge(env, profile_id, question)
        return _json({"text": result.get("snippets") or ""})

    if path == "/internal/gates" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        gate = str(body.get("gate") or "")
        room = str(body.get("room") or "")
        jake_voiced = bool(body.get("jake_voiced"))
        if not is_gate_id(gate):
            return _fail("invalid gate")
        if not room.strip():
            return _fail("String must contain at least 1 character(s)")
        result = await report_gate(db, gate, room, jake_voiced)
        if not result["ok"]:
            return _fail(result.get("detail") or "gate not passed", 400)
        return _json({"ok": True, **result["state"]})

    if path == "/internal/metrics" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        await LatencyMetricsRepo(db).create(
            type=str(body.get("type") or ""),
            reply_gap_ms=float(body.get("reply_gap_ms") or 0),
            speech_ms=float(body.get("speech_ms") or 0),
            completion_tokens=int(body.get("completion_tokens") or 0),
            prompt_tokens=int(body.get("prompt_tokens") or 0),
        )
        return _json({"ok": True})

    if path == "/internal/appointments" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        created = await AppointmentsRepo(db).create(
            name=str(body.get("name") or ""),
            phone=str(body.get("phone") or ""),
            date=str(body.get("date") or ""),
            time=str(body.get("time") or ""),
            service=str(body.get("service") or ""),
            tz=str(body.get("timezone") or ""),
        )
        return _json({"booking_id": str(created["id"])[:8].upper()})

    if path == "/internal/appointments/check" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        available = await AppointmentsRepo(db).check_slot(
            str(body.get("date") or ""), str(body.get("time") or "")
        )
        return _json({"available": available})

    if path == "/internal/appointments/next" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        settings = await get_settings(db, env)
        nxt = await next_available(
            db,
            str(body.get("date") or ""),
            str(body.get("time") or ""),
            timezone=body.get("timezone") or settings.get("timezone"),
            market=body.get("market") or settings.get("market"),
        )
        return _json({"next": nxt})

    if path == "/internal/calls" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        phone_number = str(body.get("phone_number") or "")
        outcome = str(body.get("outcome") or "")
        reason = str(body.get("reason") or "")
        room = str(body.get("room") or "")
        await CallLogsRepo(db).complete_by_room(
            room,
            phone_number=phone_number,
            lead_name=str(body.get("lead_name") or ""),
            outcome=outcome,
            reason=reason,
            duration_seconds=int(body.get("duration_seconds") or 0),
            transcript=str(body.get("transcript") or ""),
        )
        if outcome in FINAL_OUTCOMES:
            tasks = CallTasksRepo(db)
            task = await tasks.find_by_phone(phone_number)
            if task:
                await tasks.update(
                    task["id"],
                    status="done",
                    outcome=outcome,
                    room=room or task.get("room") or "",
                )
        return _json({"ok": True})

    if path == "/internal/errors" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        await ErrorLogsRepo(db).create(
            source=str(body.get("source") or ""),
            message=str(body.get("message") or ""),
            detail=str(body.get("detail") or ""),
            level=str(body.get("level") or "error"),
        )
        return _json({"ok": True})

    if path == "/internal/recordings" and method == "POST":
        recordings = getattr(env, "RECORDINGS", None)
        if recordings is None:
            return _fail("R2 recordings bucket is not bound", 503)
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        room = str(body.get("room") or "").strip()
        if not _ROOM_RE.match(room):
            return _fail("invalid room")
        kind = body.get("kind") if body.get("kind") in ("jake", "lead", "mix") else ""
        if not kind:
            return _fail("kind must be jake, lead, or mix")
        b64 = str(body.get("data_base64") or "")
        if not b64:
            return _fail("data_base64 required")
        try:
            raw = base64.b64decode(b64, validate=False)
        except Exception:
            return _fail("invalid base64")
        if not raw:
            return _fail("empty recording")
        content_type = (
            "audio/ogg" if body.get("content_type") == "audio/ogg" else "audio/wav"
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
                phone=str(body.get("phone") or ""),
                kind=kind,
                r2_key=key,
            )
        except Exception:
            pass
        return _json({"ok": True, "key": key, "bytes": len(raw)})

    if path == "/internal/redial" and method == "POST":
        try:
            from neocortex.voice.dispatch import dispatch_outbound_call
        except ImportError:
            return _fail(
                "use /api/call via LiveKit dispatch module",
                501,
            )
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        parsed = to_e164(body.get("phone"))
        if not parsed["ok"]:
            return _fail(parsed["error"])
        phone = parsed["phone"]
        attempt = max(1, int(body.get("attempt") or 1))
        if attempt > 3:
            return _fail("Max redial attempts reached", 409)
        if wants_bangla(body.get("language"), body.get("market")):
            state = await get_gates(db)
            if not state["bangla_unlocked"]:
                return _fail(
                    bangla_lock_message(state)
                    or "Bangla is locked until English hello and booking pass.",
                    403,
                )
        try:
            result = await dispatch_outbound_call(
                env, {**body, "phone": phone, "attempt": attempt}
            )
            return _json(result)
        except Exception as err:
            msg = str(err)
            if "company profile" in msg or "company_profile_id" in msg:
                return _fail(msg)
            if "not configured" in msg.lower() or "credential" in msg.lower():
                return _fail(msg, 503)
            return _fail(f"Redial failed: {msg}", 500)

    return _fail("Not found", 404)
