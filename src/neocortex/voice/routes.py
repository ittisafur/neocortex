"""Operator voice HTTP APIs — port of sales-agent `/api/call*` desk routes.

Wire in `src/entry.py` (lazy import, do not eager-load):

    from neocortex.voice.routes import handle as handle_voice

Auth: Bearer AGENT_API_TOKEN or SCOUT_API_TOKEN, or desk session cookie
(`session` via `neocortex.auth`). POST `/api/call-tasks` prefers machine
Bearer (Scout handoff); other `/api/*` accept either.

LiveKit admin work lives in `neocortex.voice.dispatch` (REST + JWT).
"""

from __future__ import annotations

import json
import random
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from workers import Response

from neocortex.auth.cookies import parse_cookie_header
from neocortex.auth.sessions import is_expired
from neocortex.db.d1 import D1
from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.recordings import RecordingsRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.voice.dispatch import (
    configured,
    count_active_rooms,
    create_agent_dispatch,
    create_room,
    delete_room,
    dispatch_outbound_call,
    list_live_call_rooms,
    list_participants,
    list_rooms,
    livekit_agent_ready,
    lk_creds,
    remove_participant,
    resolve_dispatch_profile,
    update_room_metadata,
)
from neocortex.voice.gates import (
    bangla_lock_message,
    get_gates,
    normalize_market,
    wants_bangla,
)
from neocortex.voice.internal_routes import (
    SETTING_KEYS,
    get_settings,
)
from neocortex.voice.livekit_jwt import room_join_token
from neocortex.voice.phone import to_e164, to_e164_loose

_SESSION_COOKIE = "session"
_LIVE_ROOM = re.compile(r"^(call-|sandbox-)")
_CALL_TASK_EDITABLE = frozenset({"queued", "failed"})

_FINAL_OUTCOMES = frozenset(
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

_VOICES = [
    {"id": "Puck", "label": "Puck — upbeat, energetic"},
    {"id": "Charon", "label": "Charon — informative, calm"},
    {"id": "Achird", "label": "Achird — friendly, conversational"},
    {"id": "Alnilam", "label": "Alnilam — firm, confident"},
    {"id": "Fenrir", "label": "Fenrir — excitable"},
    {"id": "Orus", "label": "Orus — firm"},
    {"id": "Schedar", "label": "Schedar — even"},
    {"id": "Umbriel", "label": "Umbriel — easy-going"},
]

_BANGLA_VOICES = [
    {"id": "bn-IN-Wavenet-A", "label": "Bangla Wavenet A — female"},
    {"id": "bn-IN-Standard-A", "label": "Bangla Standard A — female"},
    {"id": "bn-IN-Standard-B", "label": "Bangla Standard B — male"},
]


def _json(body: Any, status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


def _fail(detail: str, status: int = 400) -> Response:
    return _json({"detail": detail}, status)


async def _read_json_body(request: Any) -> dict[str, Any]:
    json_method = getattr(request, "json", None)
    if callable(json_method):
        data = await json_method()
        return data if isinstance(data, dict) else {}
    text = await request.text()
    if not text:
        return {}
    data = json.loads(text)
    return data if isinstance(data, dict) else {}


def _query_param(request: Any, name: str) -> str:
    url = getattr(request, "url", None)
    raw = url if isinstance(url, str) else str(url) if url is not None else ""
    values = parse_qs(urlparse(raw).query).get(name)
    return values[0] if values else ""


def _int_query(request: Any, name: str, default: int) -> int:
    raw = _query_param(request, name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _auth_header(request: Any) -> str:
    headers = getattr(request, "headers", None)
    if headers is None:
        return ""
    if hasattr(headers, "get"):
        return headers.get("authorization") or headers.get("Authorization") or ""
    return ""


def _bearer_token(request: Any) -> str:
    header = _auth_header(request)
    if header.startswith("Bearer "):
        return header[7:].strip()
    return ""


def _machine_auth_ok(request: Any, env: Any) -> bool:
    token = _bearer_token(request)
    if not token:
        return False
    allowed = [
        t
        for t in (
            getattr(env, "SCOUT_API_TOKEN", None) or "",
            getattr(env, "AGENT_API_TOKEN", None) or "",
        )
        if t
    ]
    return token in allowed


async def _desk_session_user(request: Any, env: Any) -> dict[str, Any] | None:
    headers = getattr(request, "headers", None)
    cookie_header = headers.get("cookie") if headers and hasattr(headers, "get") else None
    token = parse_cookie_header(cookie_header).get(_SESSION_COOKIE)
    if not token:
        return None
    db = D1(env.DB)
    session = await SessionsRepo(db).get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return None
    user = await UsersRepo(db).get_by_id(session["user_id"])
    return user


async def _require_operator_auth(request: Any, env: Any) -> Response | None:
    """401 unless machine Bearer or valid session cookie."""
    if _machine_auth_ok(request, env):
        return None
    user = await _desk_session_user(request, env)
    if user:
        return None
    return _fail("unauthorized", 401)


def _default_timezone(market: str) -> str:
    return "Asia/Dhaka" if market == "bd" else "America/New_York"


def _normalize_time_format(value: str | None) -> str:
    return "24h" if str(value or "").lower() == "24h" else "12h"


def catalog_voices(bangla_unlocked: bool) -> list[dict[str, str]]:
    return list(_VOICES) + (list(_BANGLA_VOICES) if bangla_unlocked else [])


async def bangla_blocked(env: Any, language: str | None, market: str | None) -> str:
    if not wants_bangla(language, market):
        return ""
    state = await get_gates(D1(env.DB))
    return (
        ""
        if state["bangla_unlocked"]
        else (bangla_lock_message(state) or "Bangla is locked until English hello and booking pass.")
    )


async def update_settings(db: D1, env: Any, patch: dict[str, Any]) -> dict[str, Any]:
    current = await get_settings(db, env)
    next_settings = dict(current)
    for key in SETTING_KEYS:
        if key not in patch or patch[key] is None:
            continue
        value = patch[key]
        if key in ("vad_silence_ms", "vad_prefix_padding_ms"):
            next_settings[key] = int(value)
        elif key == "vad_end_sensitivity":
            next_settings[key] = str(value).upper()
        elif key == "market":
            next_settings[key] = normalize_market(str(value))
        elif key == "time_format":
            next_settings[key] = _normalize_time_format(str(value))
        else:
            next_settings[key] = str(value)
    if not next_settings.get("timezone"):
        next_settings["timezone"] = _default_timezone(next_settings["market"])
    repo = RuntimeSettingsRepo(db)
    for key in SETTING_KEYS:
        await repo.set(key, str(next_settings[key]))
    return next_settings


async def get_slot_value_usd(db: D1) -> float | None:
    raw = await RuntimeSettingsRepo(db).get("slot_value_usd")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


async def set_slot_value_usd(db: D1, value: float | None) -> None:
    repo = RuntimeSettingsRepo(db)
    if value is None:
        await repo.set("slot_value_usd", "")
    else:
        await repo.set("slot_value_usd", str(value))


# --- call progress / drop helpers (from sales-agent call-explain + index) ---


def room_phase(exists: bool, participants: int, publishers: int) -> str:
    if not exists:
        return "gone"
    if participants <= 0:
        return "waiting"
    if participants == 1:
        return "solo"
    if publishers >= 2:
        return "connected"
    return "ringing"


def explain_outcome(
    outcome: str | None, reason: str | None
) -> dict[str, str]:
    raw = str(outcome or "").strip() or "unknown"
    why = str(reason or "").strip()
    lowered = why.lower()
    if raw == "booked":
        return {"label": "Booked", "detail": why or "Appointment saved", "tone": "ok"}
    if raw == "no_answer":
        return {
            "label": "No answer",
            "detail": why or "The phone did not pick up.",
            "tone": "bad",
        }
    if raw == "failed":
        return {
            "label": "Call failed",
            "detail": why or "The dial did not go through.",
            "tone": "bad",
        }
    if raw == "operator_dropped":
        return {"label": "Dropped", "detail": why or "Operator ended the call.", "tone": "bad"}
    if raw == "not_interested":
        return {"label": "Not interested", "detail": why or "Lead declined.", "tone": ""}
    _ = lowered  # retained for parity with fuller sales-agent matching
    return {"label": raw.replace("_", " "), "detail": why, "tone": ""}


def explain_phase(phase: str, attempt: int = 1, max_attempts: int = 3) -> dict[str, str]:
    if phase == "waiting":
        return {
            "label": f"Starting attempt {attempt}/{max_attempts}",
            "detail": "Agent is joining the room.",
        }
    if phase == "ringing":
        return {
            "label": f"Ringing · attempt {attempt}/{max_attempts}",
            "detail": "Phone is ringing.",
        }
    if phase == "connected":
        return {"label": "Connected", "detail": "Both sides are on the line."}
    if phase == "solo":
        return {"label": "Jake is alone", "detail": "The phone left the room."}
    return {"label": "Call ended", "detail": "The LiveKit room is gone."}


def is_retryable_reason(reason: str | None) -> bool:
    lowered = str(reason or "").lower()
    return any(
        t in lowered
        for t in ("408", "480", "486", "503", "resource_exhausted", "timed out", "timeout")
    )


def phone_from_call_room(room: str) -> str | None:
    match = re.match(r"^call-(\d+)-\d+$", room)
    return f"+{match.group(1)}" if match else None


def is_line_identity(identity: str) -> bool:
    ident = identity.lower()
    return ident.startswith("sip_") or ident.startswith("browser-")


def room_has_operator_drop(raw: str | None) -> bool:
    try:
        value = json.loads(raw or "")
        return bool(
            value
            and isinstance(value, dict)
            and value.get("operator_drop")
        )
    except (TypeError, ValueError):
        return "operator_drop" in str(raw or "")


def with_operator_drop_metadata(raw: str | None) -> str:
    parsed: dict[str, Any] = {}
    try:
        value = json.loads(raw or "")
        if isinstance(value, dict):
            parsed = value
    except (TypeError, ValueError):
        parsed = {}
    parsed["operator_drop"] = True
    return json.dumps(parsed)


def classify_recording_key(key: str) -> str:
    name = key.split("/")[-1] if key else key
    if name == "mix.ogg" or name.startswith("mix."):
        return "mix"
    if name.startswith("lead.") or name.startswith("sip_") or name.startswith("browser-"):
        return "lead"
    return "jake"


def safe_recording_key(key: str) -> str | None:
    cleaned = str(key or "").lstrip("/")
    if not cleaned.startswith("calls/") or ".." in cleaned:
        return None
    return cleaned


async def inspect_room(env: Any, room_name: str) -> dict[str, Any]:
    empty = {
        "exists": False,
        "participants": 0,
        "publishers": 0,
        "identities": [],
        "phase": room_phase(False, 0, 0),
        "room": room_name,
        "operator_drop": False,
    }
    lk_url, key, secret = lk_creds(env)
    if not room_name or not all(configured(v) for v in (lk_url, key, secret)):
        return empty
    try:
        found = await list_rooms(env, [room_name])
        room = next((r for r in found if r.get("name") == room_name), None)
        if not room:
            return empty
        parts = await list_participants(env, room_name)
        publishers = 0
        identities: list[str] = []
        for part in parts:
            tracks = part.get("tracks") or []
            if any(tracks):
                publishers += 1
            identities.append(str(part.get("identity") or part.get("name") or "unknown"))
        return {
            "exists": True,
            "participants": len(parts),
            "publishers": publishers,
            "identities": identities,
            "phase": room_phase(True, len(parts), publishers),
            "room": room_name,
            "operator_drop": room_has_operator_drop(room.get("metadata")),
        }
    except Exception:
        return empty


async def note_operator_drop(env: Any, room: str, write_call_row: bool = False) -> None:
    db = D1(env.DB)
    await ErrorLogsRepo(db).create(
        source="worker",
        message=f"Operator dropped {room}",
        detail=f"room={room}",
        level="info",
    )
    if not write_call_row or not room.startswith("call-"):
        return
    calls = CallLogsRepo(db)
    existing = await calls.get_by_room(room)
    outcome = str((existing or {}).get("outcome") or "").strip()
    if existing and outcome in _FINAL_OUTCOMES:
        return
    await calls.complete_by_room(
        room,
        phone_number=(existing or {}).get("phone_number")
        or phone_from_call_room(room)
        or "unknown",
        lead_name=str((existing or {}).get("lead_name") or ""),
        outcome="operator_dropped",
        reason="operator dropped the room",
        duration_seconds=int((existing or {}).get("duration_seconds") or 0),
        transcript=str((existing or {}).get("transcript") or ""),
    )


async def drop_live_rooms(env: Any, room_filter: str | None = None) -> dict[str, Any]:
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        raise RuntimeError("LiveKit credentials not configured")
    if room_filter:
        names = [room_filter]
    else:
        names = [r["name"] for r in (await count_active_rooms(env))["rooms"]]
    dropped: list[str] = []
    for name in names:
        if not _LIVE_ROOM.match(name):
            continue
        try:
            found = await list_rooms(env, [name])
            room = next((r for r in found if r.get("name") == name), None)
            if not room:
                await note_operator_drop(env, name, True)
                dropped.append(name)
                continue
            await update_room_metadata(
                env, name, with_operator_drop_metadata(room.get("metadata"))
            )
            parts = await list_participants(env, name)
            line = [p for p in parts if is_line_identity(str(p.get("identity") or ""))]
            for part in line:
                identity = str(part.get("identity") or "")
                if not identity:
                    continue
                try:
                    await remove_participant(env, name, identity)
                except Exception as err:
                    await ErrorLogsRepo(D1(env.DB)).create(
                        source="worker",
                        message=f"Operator drop remove failed for {identity}: {err}",
                        detail=f"room={name}",
                        level="warning",
                    )
            leftover = [
                p
                for p in parts
                if not is_line_identity(str(p.get("identity") or ""))
            ]
            try:
                leftover = [
                    p
                    for p in await list_participants(env, name)
                    if not is_line_identity(str(p.get("identity") or ""))
                ]
            except Exception:
                pass
            if not leftover:
                try:
                    await delete_room(env, name)
                except Exception:
                    pass
                await note_operator_drop(env, name, True)
            else:
                await note_operator_drop(env, name, False)
            dropped.append(name)
        except Exception as err:
            await ErrorLogsRepo(D1(env.DB)).create(
                source="worker",
                message=f"Operator drop failed for {name}: {err}",
                detail=f"room={name}",
                level="warning",
            )
    return {"dropped": dropped}


async def call_progress(env: Any, phone: str, hint_room: str = "") -> dict[str, Any]:
    db = D1(env.DB)
    errors = await ErrorLogsRepo(db).list(page=1, limit=40)
    calls = await CallLogsRepo(db).list(page=1, limit=20)
    latest_call = None
    for row in calls:
        if row.get("phone_number") == phone:
            latest_call = row
            break
        stored = to_e164(row.get("phone_number"))
        if stored["ok"] and stored["phone"] == phone:
            latest_call = row
            break
    explained = explain_outcome(
        (latest_call or {}).get("outcome"), (latest_call or {}).get("reason")
    )
    rooms: list[str] = []
    attempt = 1
    for row in errors:
        blob = f"{row.get('message') or ''} {row.get('detail') or ''}"
        if phone not in blob and phone.replace("+", "") not in blob:
            continue
        room_match = re.search(r"room=(call-[^\s]+)", blob)
        if room_match and room_match.group(1) not in rooms:
            rooms.append(room_match.group(1))
        attempt_match = re.search(r"attempt[= ](\d+)", blob, re.I)
        if attempt_match:
            attempt = max(attempt, int(attempt_match.group(1) or 1))
    if hint_room and hint_room not in rooms:
        rooms.insert(0, hint_room)

    live = await inspect_room(env, hint_room) if hint_room else None
    if not (live and live.get("exists")):
        for name in rooms:
            st = await inspect_room(env, name)
            if st.get("exists"):
                live = st
                break

    max_attempts = 3
    retrying = (
        not (live and live.get("exists"))
        and latest_call
        and str(latest_call.get("outcome") or "") in ("no_answer", "failed")
        and is_retryable_reason(latest_call.get("reason"))
        and attempt < max_attempts
    )
    watched = (live or {}).get("room") or hint_room
    drop_pending = bool(
        (live or {}).get("operator_drop")
        or (
            watched
            and any(
                f"Operator dropped {watched}" in str(row.get("message") or "")
                for row in errors
            )
        )
    )

    phase = (live or {}).get("phase") if (live and live.get("exists")) else "gone"
    label = explained["label"]
    detail = explained["detail"]
    if live and live.get("exists"):
        spoken = explain_phase(str(phase), attempt, max_attempts)
        label, detail = spoken["label"], spoken["detail"]
        if phase == "solo":
            detail = (
                "The phone left the room. Jake is alone — we hang up after 10s "
                "and do not call you again."
            )
        if drop_pending:
            label = "Saving tape"
            detail = "The line is down. Jake is saving the recording and transcript."
    elif retrying:
        phase = "waiting"
        label = f"Failed — retrying ({attempt}/{max_attempts})"
        detail = explained["detail"] or "SIP failed. Another attempt is starting."
    elif latest_call:
        label, detail = explained["label"], explained["detail"]
    else:
        label, detail = "Dialing", "Waiting for the agent to join."

    return {
        "phone": phone,
        "attempt": attempt,
        "max_attempts": max_attempts,
        "phase": phase,
        "label": label,
        "detail": detail,
        "room": (live or {}).get("room") or hint_room or (rooms[0] if rooms else ""),
        "exists": bool(live and live.get("exists")),
        "participants": (live or {}).get("participants") or 0,
        "publishers": (live or {}).get("publishers") or 0,
        "identities": (live or {}).get("identities") or [],
        "retrying": bool(retrying),
        "latest_call": (
            {
                "outcome": latest_call.get("outcome"),
                "reason": latest_call.get("reason"),
                "timestamp": latest_call.get("timestamp"),
                "duration_seconds": latest_call.get("duration_seconds"),
                **explained,
            }
            if latest_call
            else None
        ),
    }


# ---------------------------------------------------------------------------
# handle()
# ---------------------------------------------------------------------------


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch operator `/api/call*` and related desk routes, or None."""
    if not _owns(path, method):
        return None

    # Auth: call-tasks POST = machine Bearer; everything else = machine OR session
    if path == "/api/call-tasks" and method == "POST":
        if not _machine_auth_ok(request, env):
            return _fail("unauthorized", 401)
    else:
        denied = await _require_operator_auth(request, env)
        if denied is not None:
            return denied

    db = D1(env.DB)

    if path == "/api/call-tasks" and method == "GET":
        tasks = await CallTasksRepo(db).list(_int_query(request, "limit", 50))
        return _json({"tasks": tasks})

    if path == "/api/call-tasks" and method == "POST":
        return await _handle_create_call_task(request, env, db)

    if path.startswith("/api/call-tasks/") and method == "POST" and path.endswith("/dial"):
        return await _handle_dial_call_task(env, db, path.split("/")[3] or "")

    if path.startswith("/api/call-tasks/") and method == "PATCH":
        task_id = _call_task_id_from_path(path)
        if task_id and "/" not in path[len("/api/call-tasks/") :]:
            return await _handle_patch_call_task(request, db, task_id)

    if path.startswith("/api/call-tasks/") and method == "POST" and path.endswith("/cancel"):
        task_id = path.split("/")[3] or ""
        return await _handle_cancel_call_task(db, task_id)

    if path == "/api/call" and method == "POST":
        return await _handle_dispatch_call(request, env)

    if path == "/api/call/drop" and method == "POST":
        return await _handle_drop_call(request, env)

    if path == "/api/call-status" and method == "GET":
        lk_url, key, secret = lk_creds(env)
        if not all(configured(v) for v in (lk_url, key, secret)):
            return _fail("LiveKit credentials not configured", 503)
        room_name = _query_param(request, "room").strip()
        if not room_name:
            return _fail("room required")
        return _json(await inspect_room(env, room_name))

    if path == "/api/call-progress" and method == "GET":
        parsed = to_e164(_query_param(request, "phone"))
        if not parsed["ok"]:
            return _fail(parsed["error"])
        return _json(
            await call_progress(env, parsed["phone"], _query_param(request, "room") or "")
        )

    if path == "/api/recordings" and method == "GET":
        room = _query_param(request, "room").strip()
        raw_phone = _query_param(request, "phone")
        parsed_phone = to_e164(raw_phone) if raw_phone.strip() else {"ok": False}
        phone = parsed_phone["phone"] if parsed_phone.get("ok") else raw_phone.strip()
        items_raw = await RecordingsRepo(db).list(room=room, phone=phone, limit=50)
        items = [
            {
                "kind": classify_recording_key(str(r.get("r2_key") or "")),
                "key": r.get("r2_key"),
                "url": f"/api/recordings/file?key={r.get('r2_key')}",
                "room": r.get("room"),
            }
            for r in items_raw
        ]
        rooms = [room] if room else ([r.get("room") for r in items_raw if r.get("room")])
        return _json(
            {
                "items": items,
                "rooms": list(dict.fromkeys(rooms)),
                "r2": bool(getattr(env, "RECORDINGS", None)),
                "egress": bool(
                    getattr(env, "R2_ACCESS_KEY_ID", None)
                    and getattr(env, "R2_SECRET_ACCESS_KEY", None)
                ),
            }
        )

    if path == "/api/recordings/file" and method == "GET":
        key = safe_recording_key(_query_param(request, "key") or "")
        if not key:
            return _fail("invalid key")
        bucket = getattr(env, "RECORDINGS", None)
        if not bucket:
            return _fail("R2 recordings bucket is not bound", 503)
        obj = await bucket.get(key)
        if not obj:
            return _fail("recording not found — file was never uploaded", 404)
        content_type = "audio/ogg"
        meta = getattr(obj, "httpMetadata", None)
        if meta and getattr(meta, "contentType", None):
            content_type = meta.contentType
        body = getattr(obj, "body", obj)
        return Response(
            body,
            headers={
                "content-type": content_type,
                "cache-control": "private, max-age=3600",
            },
        )

    if path == "/api/calls/live" and method == "GET":
        live = await list_live_call_rooms(env)
        logs = CallLogsRepo(db)
        for item in live:
            row = await logs.get_by_room(str(item.get("room") or ""))
            if not row:
                continue
            if not item.get("phone"):
                item["phone"] = row.get("phone_number") or ""
            if not item.get("lead_name"):
                item["lead_name"] = row.get("lead_name") or ""
            item["call_log_id"] = row.get("id")
            item["outcome"] = row.get("outcome") or ""
            item["reason"] = row.get("reason") or ""
        return _json({"active_calls": len(live), "rooms": live})

    if path.startswith("/api/calls/") and method == "GET":
        call_id = path[len("/api/calls/") :]
        if not call_id or "/" in call_id or call_id == "live":
            return None
        call = await CallLogsRepo(db).get(call_id)
        if not call:
            return _fail("not found", 404)
        return _json(call)

    if path == "/api/calls" and method == "GET":
        return _json(
            await CallLogsRepo(db).list(
                page=_int_query(request, "page", 1),
                limit=_int_query(request, "limit", 20),
            )
        )

    if path == "/api/appointments" and method == "GET":
        return _json(
            await AppointmentsRepo(db).list_with_call(
                page=_int_query(request, "page", 1),
                limit=_int_query(request, "limit", 20),
            )
        )

    if path == "/api/errors" and method == "GET":
        return _json(
            await ErrorLogsRepo(db).list(
                page=_int_query(request, "page", 1),
                limit=_int_query(request, "limit", 20),
            )
        )

    if path == "/api/texts" and method == "GET":
        raw_phone = _query_param(request, "phone")
        phone = ""
        if raw_phone.strip():
            parsed = to_e164_loose(raw_phone)
            if not parsed["ok"]:
                return _fail(parsed["error"])
            phone = parsed["phone"]
        return _json(
            await InboundTextsRepo(db).list(
                phone=phone,
                page=_int_query(request, "page", 1),
                limit=_int_query(request, "limit", 20),
            )
        )

    if path == "/api/metrics/latency" and method == "GET":
        return _json(await LatencyMetricsRepo(db).get_latency())

    if path == "/api/shift" and method == "GET":
        # Minimal stub — full Zadarma cost / series port is out of scope.
        range_name = _query_param(request, "range") or "today"
        calls = await CallLogsRepo(db).list(page=1, limit=200)
        booked = sum(1 for c in calls if c.get("outcome") == "booked")
        talk_minutes = round(
            sum(int(c.get("duration_seconds") or 0) for c in calls) / 60, 2
        )
        return _json(
            {
                "range": range_name,
                "kpis": {
                    "calls": len(calls),
                    "booked": booked,
                    "talk_minutes": talk_minutes,
                },
                "series": [],
                "outcomes": {},
                "latency": await LatencyMetricsRepo(db).get_latency(),
                "cost": {
                    "pstn_est_usd": round(talk_minutes * 0.012, 4),
                    "zadarma_billed_usd": None,
                    "note": "stub — full shift summary not ported",
                },
            }
        )

    if path == "/api/settings" and method == "GET":
        state = await get_gates(db)
        return _json(
            {
                "settings": await get_settings(db, env),
                "voices": catalog_voices(state["bangla_unlocked"]),
                "slot_value_usd": await get_slot_value_usd(db),
                "gates": state,
            }
        )

    if path == "/api/settings" and method == "POST":
        try:
            body = await _read_json_body(request)
        except (ValueError, TypeError):
            return _fail("invalid json body")
        slot_value = body.pop("slot_value_usd", None) if "slot_value_usd" in body else None
        patch = {k: body[k] for k in SETTING_KEYS if k in body}
        if patch.get("vad_end_sensitivity"):
            patch["vad_end_sensitivity"] = str(patch["vad_end_sensitivity"]).upper()
            if patch["vad_end_sensitivity"] not in ("HIGH", "LOW"):
                return _fail("vad_end_sensitivity must be HIGH or LOW")
        state = await get_gates(db)
        voices = catalog_voices(state["bangla_unlocked"])
        if patch.get("voice") and not any(v["id"] == patch["voice"] for v in voices):
            return _fail(f"Unknown voice {patch['voice']}")
        if patch.get("market"):
            patch["market"] = normalize_market(str(patch["market"]))
            if not patch.get("timezone"):
                patch["timezone"] = _default_timezone(patch["market"])
        blocked = await bangla_blocked(
            env, patch.get("language"), patch.get("market")
        )
        if blocked:
            return _fail(blocked, 403)
        settings = await update_settings(db, env, patch)
        if "slot_value_usd" in body or slot_value is not None:
            await set_slot_value_usd(db, slot_value)
        return _json(
            {
                "settings": settings,
                "voices": voices,
                "slot_value_usd": await get_slot_value_usd(db),
                "gates": await get_gates(db),
            }
        )

    if path == "/api/sandbox/token" and method == "POST":
        return await _handle_sandbox_token(request, env)

    return None


def _owns(path: str, method: str) -> bool:
    if path == "/api/call" and method == "POST":
        return True
    if path == "/api/call/drop" and method == "POST":
        return True
    if path == "/api/call-status" and method == "GET":
        return True
    if path == "/api/call-progress" and method == "GET":
        return True
    if path == "/api/call-tasks" and method in ("GET", "POST"):
        return True
    if path.startswith("/api/call-tasks/") and method == "POST" and path.endswith("/dial"):
        return True
    if path.startswith("/api/call-tasks/") and method == "POST" and path.endswith("/cancel"):
        return True
    if path.startswith("/api/call-tasks/") and method == "PATCH":
        rest = path[len("/api/call-tasks/") :]
        if rest and "/" not in rest:
            return True
    if path == "/api/calls" and method == "GET":
        return True
    if path == "/api/calls/live" and method == "GET":
        return True
    if path.startswith("/api/calls/") and method == "GET":
        return True
    if path == "/api/appointments" and method == "GET":
        return True
    if path == "/api/errors" and method == "GET":
        return True
    if path == "/api/texts" and method == "GET":
        return True
    if path in ("/api/recordings", "/api/recordings/file") and method == "GET":
        return True
    if path == "/api/settings" and method in ("GET", "POST"):
        return True
    if path == "/api/metrics/latency" and method == "GET":
        return True
    if path == "/api/shift" and method == "GET":
        return True
    if path == "/api/sandbox/token" and method == "POST":
        return True
    return False


def _call_task_id_from_path(path: str) -> str:
    return path[len("/api/call-tasks/") :].split("/")[0]


async def _handle_patch_call_task(request: Any, db: D1, task_id: str) -> Response:
    repo = CallTasksRepo(db)
    task = await repo.get(task_id)
    if not task:
        return _fail("not found", 404)
    if task["status"] not in _CALL_TASK_EDITABLE:
        return _fail("only queued or failed tasks can be edited")
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _fail("invalid json body")

    patch: dict[str, Any] = {}
    if "phone" in body:
        phone_parsed = to_e164(str(body.get("phone") or ""))
        if not phone_parsed["ok"]:
            return _fail(phone_parsed["error"])
        patch["phone"] = phone_parsed["phone"]
    if "lead_name" in body:
        patch["lead_name"] = str(body.get("lead_name") or "")
    if "company_name" in body:
        patch["company_name"] = str(body.get("company_name") or "")
    if "company_profile_id" in body:
        profile_id = str(body.get("company_profile_id") or "").strip()
        if not profile_id:
            return _fail("company_profile_id cannot be empty")
        profile = await ProfilesRepo(db).get(profile_id)
        if not profile:
            return _fail("unknown company profile")
        patch["company_profile_id"] = profile["id"]
    if "call_opener" in body:
        patch["call_opener"] = str(body.get("call_opener") or "")
    if "messaging_angle" in body:
        patch["messaging_angle"] = str(body.get("messaging_angle") or "")
    if "pain_points" in body:
        raw = body.get("pain_points")
        patch["pain_points"] = raw if isinstance(raw, list) else []
    if "qualification_questions" in body:
        raw = body.get("qualification_questions")
        patch["qualification_questions"] = raw if isinstance(raw, list) else []

    updated = await repo.update(task_id, **patch)
    return _json({"task": updated or task})


async def _handle_cancel_call_task(db: D1, task_id: str) -> Response:
    repo = CallTasksRepo(db)
    task = await repo.get(task_id)
    if not task:
        return _fail("not found", 404)
    if task["status"] not in _CALL_TASK_EDITABLE:
        return _fail("only queued or failed tasks can be cancelled")
    updated = await repo.update(task_id, status="cancelled")
    return _json({"task": updated or task})


async def _handle_create_call_task(request: Any, env: Any, db: D1) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _fail("invalid json body")
    phone_parsed = to_e164(str(body.get("phone") or ""))
    if not phone_parsed["ok"]:
        return _fail(phone_parsed["error"])
    profile_id = str(body.get("company_profile_id") or "").strip()
    if not profile_id:
        return _fail("company_profile_id is required")
    profile = await ProfilesRepo(db).get(profile_id)
    if not profile:
        return _fail("unknown company profile")

    task = await CallTasksRepo(db).create(
        phone=phone_parsed["phone"],
        lead_name=str(body.get("lead_name") or ""),
        company_name=str(body.get("company_name") or ""),
        company_profile_id=profile["id"],
        business_id=str(body.get("business_id") or ""),
        call_opener=str(body.get("call_opener") or ""),
        messaging_angle=str(body.get("messaging_angle") or ""),
        pain_points=body.get("pain_points") or [],
        qualification_questions=body.get("qualification_questions") or [],
        scout_handoff_id=str(body.get("scout_handoff_id") or ""),
        scout_callback_url=str(body.get("scout_callback_url") or ""),
        scout_callback_secret=str(body.get("scout_callback_secret") or ""),
    )

    should_dial = body.get("auto_dial") is not False
    if should_dial:
        try:
            dispatched = await dispatch_outbound_call(
                env,
                {
                    "phone": task["phone"],
                    "lead_name": task.get("lead_name") or body.get("company_name") or "there",
                    "company_profile_id": task["company_profile_id"],
                    "call_opener": task.get("call_opener") or "",
                    "messaging_angle": task.get("messaging_angle") or "",
                    "pain_points": task.get("pain_points") or [],
                    "qualification_questions": task.get("qualification_questions") or [],
                    "company_name": task.get("company_name") or "",
                    "scout_handoff_id": task.get("scout_handoff_id") or "",
                    "call_task_id": task["id"],
                },
            )
            updated = await CallTasksRepo(db).update(
                task["id"], status="dialing", room=dispatched["room"]
            )
            return _json(
                {"id": task["id"], "task": updated or task, "dispatch": dispatched},
                201,
            )
        except Exception as err:
            msg = str(err)
            await CallTasksRepo(db).update(task["id"], status="failed", error=msg)
            return _fail(msg, 500)
    return _json({"id": task["id"], "task": task}, 201)


async def _handle_dial_call_task(env: Any, db: D1, task_id: str) -> Response:
    task = await CallTasksRepo(db).get(task_id)
    if not task:
        return _fail("not found", 404)
    try:
        dispatched = await dispatch_outbound_call(
            env,
            {
                "phone": task["phone"],
                "lead_name": task.get("lead_name") or "there",
                "company_profile_id": task["company_profile_id"],
                "call_opener": task.get("call_opener") or "",
                "messaging_angle": task.get("messaging_angle") or "",
                "pain_points": task.get("pain_points") or [],
                "qualification_questions": task.get("qualification_questions") or [],
                "company_name": task.get("company_name") or "",
                "scout_handoff_id": task.get("scout_handoff_id") or "",
                "call_task_id": task["id"],
            },
        )
        updated = await CallTasksRepo(db).update(
            task["id"], status="dialing", room=dispatched["room"]
        )
        return _json({"task": updated or task, "dispatch": dispatched})
    except Exception as err:
        msg = str(err)
        await CallTasksRepo(db).update(task["id"], status="failed", error=msg)
        return _fail(msg, 500)


async def _handle_dispatch_call(request: Any, env: Any) -> Response:
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return _fail("LiveKit credentials not configured")
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _fail("invalid json body")
    if not str(body.get("phone") or "").strip():
        return _fail("Phone is required")
    if not str(body.get("company_profile_id") or "").strip():
        return _fail("company_profile_id is required")
    parsed = to_e164(body.get("phone"))
    if not parsed["ok"]:
        return _fail(parsed["error"])
    agent = await livekit_agent_ready(env)
    if not agent["registered"]:
        return _fail("LiveKit agent is not registered yet", 503)
    blocked = await bangla_blocked(env, body.get("language"), body.get("market"))
    if blocked:
        return _fail(blocked, 403)
    try:
        await resolve_dispatch_profile(env, body)
    except ValueError as err:
        return _fail(str(err))
    try:
        return _json(
            await dispatch_outbound_call(
                env, {**body, "phone": parsed["phone"], "attempt": body.get("attempt") or 1}
            )
        )
    except Exception as err:
        msg = str(err)
        if "company profile" in msg or "company_profile_id" in msg:
            return _fail(msg)
        return _fail(f"Dispatch failed: {msg}", 500)


async def _handle_drop_call(request: Any, env: Any) -> Response:
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return _fail("LiveKit credentials not configured", 503)
    try:
        raw = await _read_json_body(request)
    except (ValueError, TypeError):
        raw = {}
    room = str(raw.get("room") or "").strip()
    if room and not _LIVE_ROOM.match(room):
        return _fail("room must start with call- or sandbox-")
    try:
        result = await drop_live_rooms(env, room or None)
        return _json({"ok": True, "dropped": result["dropped"]})
    except Exception as err:
        return _fail(f"Drop failed: {err}", 500)


async def _handle_sandbox_token(request: Any, env: Any) -> Response:
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return _fail("LiveKit credentials not configured")
    agent = await livekit_agent_ready(env)
    if not agent["registered"]:
        return _fail("LiveKit agent is not registered yet", 503)
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _fail("invalid json body")
    if not str(body.get("company_profile_id") or "").strip():
        return _fail("company_profile_id is required")
    blocked = await bangla_blocked(env, body.get("language"), body.get("market"))
    if blocked:
        return _fail(blocked, 403)
    try:
        resolved = await resolve_dispatch_profile(env, body)
    except ValueError as err:
        return _fail(str(err))
    room_name = f"sandbox-{random.randint(1000, 9999)}"
    identity = f"browser-{random.randint(1000, 9999)}"
    try:
        token = room_join_token(
            key,
            secret,
            identity=identity,
            room=room_name,
            name="Browser sandbox",
        )
        await create_room(env, room_name)
        await create_agent_dispatch(
            env,
            room_name,
            json.dumps(
                {
                    "lead_name": body.get("lead_name") or "there",
                    "company_profile_id": resolved["profile"]["id"],
                    "requested_service": resolved["requested_service"],
                    "hello_test": bool(body.get("hello_test")),
                    "language": body.get("language") or "",
                    "market": body.get("market") or "",
                }
            ),
        )
        return _json(
            {"url": lk_url, "token": token, "room": room_name, "identity": identity}
        )
    except Exception as err:
        return _fail(f"Sandbox session failed: {err}", 500)
