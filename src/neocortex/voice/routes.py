"""Operator voice HTTP APIs — port of sales-agent `/api/call*` desk routes.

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

from fastapi import APIRouter, Depends, Request
from starlette.responses import Response

from neocortex.api.deps import (
    get_db,
    get_env,
    json_body,
    query_model,
    require_machine,
    require_operator,
    session_user,
    viewer_scope,
)
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response, stream_response
from neocortex.auth.roles import is_staff
from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.session import Database
from neocortex.scout.compliance import CallBlockedError, can_ai_call
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.recordings import RecordingsRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.obs import error_text, log_error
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
    BANGLA_VOICES,
    REALTIME_VOICES,
    SETTING_KEYS,
    VOICE_ENGINES,
    VOICE_MODEL_IDS,
    VOICE_MODELS,
    get_settings,
    normalize_voice,
    normalize_voice_engine,
    normalize_voice_model,
)
from neocortex.voice.livekit_jwt import room_join_token
from neocortex.voice.phone import to_e164, to_e164_loose
from neocortex.voice.schemas import (
    CallProgressQuery,
    CallStatusQuery,
    CallTasksQuery,
    CreateCallTaskBody,
    DispatchCallBody,
    DropCallBody,
    PageQuery,
    PatchCallTaskBody,
    RecordingFileQuery,
    RecordingsQuery,
    SandboxTokenBody,
    SettingsPatchBody,
    ShiftQuery,
    TextsQuery,
)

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

_DETAIL = ErrorStyle(shape="detail")
_DROP_BODY = ErrorStyle(shape="detail", invalid_json_as_empty=True)


def _fail(detail: str, status: int = 400) -> None:
    raise ApiError(status, {"detail": detail})


def _db(env: Any) -> Database:
    return Database(env.DB)


def _default_timezone(market: str) -> str:
    return "Asia/Dhaka" if market == "bd" else "America/Chicago"


def _normalize_time_format(value: str | None) -> str:
    return "24h" if str(value or "").lower() == "24h" else "12h"


def catalog_voices(bangla_unlocked: bool) -> list[dict[str, str]]:
    return [dict(v) for v in REALTIME_VOICES] + (
        [dict(v) for v in BANGLA_VOICES] if bangla_unlocked else []
    )


def catalog_models() -> list[dict[str, str]]:
    return [dict(m) for m in VOICE_MODELS]


async def bangla_blocked(env: Any, language: str | None, market: str | None) -> str:
    if not wants_bangla(language, market):
        return ""
    state = await get_gates(_db(env))
    return (
        ""
        if state["bangla_unlocked"]
        else (bangla_lock_message(state) or "Bangla is locked until English hello and booking pass.")
    )


async def update_settings(db: Any, env: Any, patch: dict[str, Any]) -> dict[str, Any]:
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
        elif key == "voice_engine":
            next_settings[key] = normalize_voice_engine(value)
        elif key == "voice_model":
            next_settings[key] = normalize_voice_model(value)
        else:
            next_settings[key] = str(value)
    if not next_settings.get("timezone"):
        next_settings["timezone"] = _default_timezone(next_settings["market"])
    next_settings["voice"] = normalize_voice(
        next_settings["voice"],
        next_settings["language"],
        next_settings["market"],
        next_settings["voice_model"],
    )
    repo = RuntimeSettingsRepo(db)
    for key in SETTING_KEYS:
        await repo.set(key, str(next_settings[key]))
    return next_settings


async def get_slot_value_usd(db: Any) -> float | None:
    raw = await RuntimeSettingsRepo(db).get("slot_value_usd")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


async def set_slot_value_usd(db: Any, value: float | None) -> None:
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
    db = _db(env)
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
                    await ErrorLogsRepo(_db(env)).create(
                        source="worker",
                        message=f"Operator drop remove failed for {identity}: {error_text(err)}",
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
            await ErrorLogsRepo(_db(env)).create(
                source="worker",
                message=f"Operator drop failed for {name}: {error_text(err)}",
                detail=f"room={name}",
                level="warning",
            )
    return {"dropped": dropped}


async def call_progress(env: Any, phone: str, hint_room: str = "") -> dict[str, Any]:
    db = _db(env)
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


router = APIRouter()
operator_router = domain_router(
    errors=_DETAIL,
    auth=require_operator,
    dependencies=[Depends(viewer_scope)],
)
machine_router = domain_router(errors=_DETAIL, auth=require_machine)
drop_router = domain_router(
    errors=_DROP_BODY,
    auth=require_operator,
    dependencies=[Depends(viewer_scope)],
)


async def _livekit_configured_400(request: Request) -> None:
    env = get_env(request)
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        _fail("LiveKit credentials not configured")


async def _livekit_configured_503(request: Request) -> None:
    env = get_env(request)
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        _fail("LiveKit credentials not configured", 503)


async def _agent_registered(request: Request) -> None:
    agent = await livekit_agent_ready(get_env(request))
    if not agent["registered"]:
        _fail("LiveKit agent is not registered yet", 503)


async def _editable_call_task(task_id: str, db: Any = Depends(get_db)) -> dict[str, Any]:
    task = await CallTasksRepo(db).get(task_id)
    if not task:
        _fail("not found", 404)
    if task["status"] not in _CALL_TASK_EDITABLE:
        _fail("only queued or failed tasks can be edited")
    return task


async def _cancellable_call_task(task_id: str, db: Any = Depends(get_db)) -> dict[str, Any]:
    task = await CallTasksRepo(db).get(task_id)
    if not task:
        _fail("not found", 404)
    if task["status"] not in _CALL_TASK_EDITABLE:
        _fail("only queued or failed tasks can be cancelled")
    return task


async def _dial_task(
    env: Any,
    db: Any,
    task: dict[str, Any],
    *,
    lead_fallback: str,
    user: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    claimed = await CallTasksRepo(db).claim_for_dial(task["id"])
    if claimed is None:
        current = await CallTasksRepo(db).get(task["id"])
        if current is None:
            _fail("not found", 404)
        _fail("task is not available to dial")
    try:
        dispatched = await dispatch_outbound_call(
            env,
            {
                "phone": claimed["phone"],
                "lead_name": claimed.get("lead_name") or lead_fallback,
                "company_profile_id": claimed["company_profile_id"],
                "call_opener": claimed.get("call_opener") or "",
                "messaging_angle": claimed.get("messaging_angle") or "",
                "pain_points": claimed.get("pain_points") or [],
                "qualification_questions": claimed.get("qualification_questions") or [],
                "company_name": claimed.get("company_name") or "",
                "scout_handoff_id": claimed.get("scout_handoff_id") or "",
                "call_task_id": claimed["id"],
                "consent_ref": claimed.get("consent_ref") or "",
                "business_id": claimed.get("business_id") or "",
            },
            staff_call=is_staff(user),
            placed_by=str((user or {}).get("id") or ""),
        )
    except CallBlockedError as err:
        msg = error_text(err)
        await CallTasksRepo(db).update(claimed["id"], status="failed", error=msg)
        _fail(msg, 403)
    except Exception as err:
        msg = error_text(err)
        await CallTasksRepo(db).update(claimed["id"], status="failed", error=msg)
        raise
    try:
        updated = await CallTasksRepo(db).update(
            claimed["id"], status="dialing", room=dispatched["room"]
        )
        return updated or claimed, dispatched
    except Exception as err:
        # The call is already placed. Leave the task `dialing` so it cannot
        # be claimed again; a failed room write must not make it redialable.
        log_error("dial_room_write_failed", err, task_id=claimed["id"])
        return claimed, dispatched


@operator_router.get("/api/call-tasks")
async def list_call_tasks(
    query: CallTasksQuery = query_model(CallTasksQuery),
    db: Any = Depends(get_db),
) -> Response:
    tasks = await CallTasksRepo(db).list(query.limit)
    return json_response({"tasks": tasks})


@machine_router.post("/api/call-tasks")
async def create_call_task(
    request: Request,
    body: CreateCallTaskBody = json_body(CreateCallTaskBody),
    db: Any = Depends(get_db),
) -> Response:
    env = get_env(request)
    phone_parsed = to_e164(body.phone)
    profile = await ProfilesRepo(db).get(body.company_profile_id)
    if not profile:
        _fail("unknown company profile")

    consent_ref = body.consent_ref
    decision = await can_ai_call(
        db,
        phone=phone_parsed["phone"],
        business_id=body.business_id,
        consent_ref=consent_ref,
    )
    if not decision.allowed:
        _fail(f"Call blocked ({decision.market}): {decision.reason}", 403)

    task = await CallTasksRepo(db).create(
        phone=phone_parsed["phone"],
        consent_ref=consent_ref,
        lead_name=body.lead_name,
        company_name=body.company_name,
        company_profile_id=profile["id"],
        business_id=body.business_id,
        call_opener=body.call_opener,
        messaging_angle=body.messaging_angle,
        pain_points=body.pain_points,
        qualification_questions=body.qualification_questions,
        scout_handoff_id=body.scout_handoff_id,
        scout_callback_url=body.scout_callback_url,
        scout_callback_secret=body.scout_callback_secret,
    )

    should_dial = body.auto_dial is not False
    if should_dial:
        try:
            updated, dispatched = await _dial_task(
                env,
                db,
                task,
                lead_fallback=body.company_name or "there",
            )
            return json_response(
                {"id": task["id"], "task": updated or task, "dispatch": dispatched},
                201,
            )
        except ApiError:
            raise
        except Exception as err:
            _fail(error_text(err), 500)
    return json_response({"id": task["id"], "task": task}, 201)


@operator_router.post("/api/call-tasks/{task_id}/dial")
async def dial_call_task(
    task_id: str,
    request: Request,
    db: Any = Depends(get_db),
    user: dict[str, Any] | None = Depends(session_user),
) -> Response:
    task = await CallTasksRepo(db).get(task_id)
    if not task:
        _fail("not found", 404)
    try:
        updated, dispatched = await _dial_task(
            env=get_env(request), db=db, task=task, lead_fallback="there", user=user
        )
        return json_response({"task": updated or task, "dispatch": dispatched})
    except ApiError:
        raise
    except Exception as err:
        _fail(error_text(err), 500)


@operator_router.patch("/api/call-tasks/{task_id}")
async def patch_call_task(
    task_id: str,
    task: dict[str, Any] = Depends(_editable_call_task),
    body: PatchCallTaskBody = json_body(PatchCallTaskBody),
    db: Any = Depends(get_db),
) -> Response:
    fields = body.model_fields_set
    patch: dict[str, Any] = {}
    if "phone" in fields:
        phone_parsed = to_e164(str(body.phone or ""))
        if not phone_parsed["ok"]:
            _fail(phone_parsed["error"])
        patch["phone"] = phone_parsed["phone"]
        # Consent is for one number. A new phone keeps consent only when the
        # client sends a fresh consent_ref for that number.
        if patch["phone"] != task["phone"]:
            patch["consent_ref"] = str(body.consent_ref or "").strip()
    if "lead_name" in fields:
        patch["lead_name"] = str(body.lead_name or "")
    if "company_name" in fields:
        patch["company_name"] = str(body.company_name or "")
    if "company_profile_id" in fields:
        profile_id = str(body.company_profile_id or "").strip()
        if not profile_id:
            _fail("company_profile_id cannot be empty")
        profile = await ProfilesRepo(db).get(profile_id)
        if not profile:
            _fail("unknown company profile")
        patch["company_profile_id"] = profile["id"]
    if "call_opener" in fields:
        patch["call_opener"] = str(body.call_opener or "")
    if "messaging_angle" in fields:
        patch["messaging_angle"] = str(body.messaging_angle or "")
    if "pain_points" in fields:
        pain = body.pain_points
        patch["pain_points"] = pain if isinstance(pain, list) else []
    if "qualification_questions" in fields:
        questions = body.qualification_questions
        patch["qualification_questions"] = questions if isinstance(questions, list) else []

    updated = await CallTasksRepo(db).update_if_editable(task_id, **patch)
    if updated is None:
        current = await CallTasksRepo(db).get(task_id)
        if current is None:
            _fail("not found", 404)
        _fail("only queued or failed tasks can be edited")
    return json_response({"task": updated})


@operator_router.post("/api/call-tasks/{task_id}/cancel")
async def cancel_call_task(
    task: dict[str, Any] = Depends(_cancellable_call_task),
    db: Any = Depends(get_db),
) -> Response:
    updated = await CallTasksRepo(db).update_if_editable(task["id"], status="cancelled")
    if updated is None:
        current = await CallTasksRepo(db).get(task["id"])
        if current is None:
            _fail("not found", 404)
        _fail("only queued or failed tasks can be cancelled")
    return json_response({"task": updated})


@operator_router.post("/api/call")
async def dispatch_call(
    request: Request,
    _: None = Depends(_livekit_configured_400),
    body: DispatchCallBody = json_body(DispatchCallBody),
    user: dict[str, Any] | None = Depends(session_user),
) -> Response:
    env = get_env(request)
    raw = body.model_dump()
    parsed = to_e164(body.phone)
    agent = await livekit_agent_ready(env)
    if not agent["registered"]:
        _fail("LiveKit agent is not registered yet", 503)
    blocked = await bangla_blocked(env, body.language, body.market)
    if blocked:
        _fail(blocked, 403)
    try:
        await resolve_dispatch_profile(env, raw)
    except ValueError as err:
        _fail(error_text(err))
    try:
        return json_response(
            await dispatch_outbound_call(
                env,
                {**raw, "phone": parsed["phone"], "attempt": body.attempt or 1},
                staff_call=is_staff(user),
                placed_by=str((user or {}).get("id") or ""),
            )
        )
    except CallBlockedError as err:
        _fail(error_text(err), 403)
    except Exception as err:
        msg = error_text(err)
        if "company profile" in msg or "company_profile_id" in msg:
            _fail(msg)
        _fail(f"Dispatch failed: {msg}", 500)


@drop_router.post("/api/call/drop")
async def drop_call(
    request: Request,
    _: None = Depends(_livekit_configured_503),
    body: DropCallBody = json_body(DropCallBody, style=_DROP_BODY),
) -> Response:
    room = body.room.strip()
    if room and not _LIVE_ROOM.match(room):
        _fail("room must start with call- or sandbox-")
    try:
        result = await drop_live_rooms(get_env(request), room or None)
        return json_response({"ok": True, "dropped": result["dropped"]})
    except Exception as err:
        _fail(f"Drop failed: {error_text(err)}", 500)


@operator_router.get("/api/call-status")
async def call_status(
    request: Request,
    _: None = Depends(_livekit_configured_503),
    query: CallStatusQuery = query_model(CallStatusQuery),
) -> Response:
    room_name = query.room.strip()
    if not room_name:
        _fail("room required")
    return json_response(await inspect_room(get_env(request), room_name))


@operator_router.get("/api/call-progress")
async def get_call_progress(
    request: Request,
    query: CallProgressQuery = query_model(CallProgressQuery),
) -> Response:
    parsed = to_e164(query.phone)
    if not parsed["ok"]:
        _fail(parsed["error"])
    return json_response(
        await call_progress(get_env(request), parsed["phone"], query.room or "")
    )


@operator_router.get("/api/recordings")
async def list_recordings(
    request: Request,
    query: RecordingsQuery = query_model(RecordingsQuery),
    db: Any = Depends(get_db),
) -> Response:
    env = get_env(request)
    room = query.room.strip()
    raw_phone = query.phone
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
    return json_response(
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


@operator_router.get("/api/recordings/file")
async def recording_file(
    request: Request,
    query: RecordingFileQuery = query_model(RecordingFileQuery),
) -> Response:
    key = safe_recording_key(query.key or "")
    if not key:
        _fail("invalid key")
    env = get_env(request)
    bucket = getattr(env, "RECORDINGS", None)
    if not bucket:
        _fail("R2 recordings bucket is not bound", 503)
    obj = await bucket.get(key)
    if not obj:
        _fail("recording not found — file was never uploaded", 404)
    content_type = "audio/ogg"
    meta = getattr(obj, "httpMetadata", None)
    if meta and getattr(meta, "contentType", None):
        content_type = meta.contentType
    body = getattr(obj, "body", obj)
    headers = {
        "content-type": content_type,
        "cache-control": "private, max-age=3600",
    }
    if isinstance(body, (bytes, bytearray)):
        return Response(content=bytes(body), headers=headers)
    if isinstance(body, str):
        return Response(content=body.encode("utf-8"), headers=headers)
    return stream_response(body, headers=headers)


@operator_router.get("/api/calls/live")
async def live_calls(
    request: Request,
    db: Any = Depends(get_db),
) -> Response:
    live = await list_live_call_rooms(get_env(request))
    logs = CallLogsRepo(db)
    by_room = await logs.list_by_rooms([str(item.get("room") or "") for item in live])
    for item in live:
        row = by_room.get(str(item.get("room") or ""))
        if not row:
            continue
        if not item.get("phone"):
            item["phone"] = row.get("phone_number") or ""
        if not item.get("lead_name"):
            item["lead_name"] = row.get("lead_name") or ""
        item["call_log_id"] = row.get("id")
        item["outcome"] = row.get("outcome") or ""
        item["reason"] = row.get("reason") or ""
    return json_response({"active_calls": len(live), "rooms": live})


@operator_router.get("/api/calls/{call_id}")
async def get_call(call_id: str, db: Any = Depends(get_db)) -> Response:
    if not call_id or "/" in call_id or call_id == "live":
        _fail("not found", 404)
    call = await CallLogsRepo(db).get(call_id)
    if not call:
        _fail("not found", 404)
    return json_response(call)


@operator_router.get("/api/calls")
async def list_calls(
    query: PageQuery = query_model(PageQuery),
    db: Any = Depends(get_db),
) -> Response:
    return json_response(await CallLogsRepo(db).list(page=query.page, limit=query.limit))


@operator_router.get("/api/appointments")
async def list_appointments(
    query: PageQuery = query_model(PageQuery),
    db: Any = Depends(get_db),
) -> Response:
    return json_response(
        await AppointmentsRepo(db).list_with_call(page=query.page, limit=query.limit)
    )


@operator_router.get("/api/errors")
async def list_errors(
    query: PageQuery = query_model(PageQuery),
    db: Any = Depends(get_db),
) -> Response:
    return json_response(
        await ErrorLogsRepo(db).list(page=query.page, limit=query.limit)
    )


@operator_router.get("/api/texts")
async def list_texts(
    query: TextsQuery = query_model(TextsQuery),
    db: Any = Depends(get_db),
) -> Response:
    raw_phone = query.phone
    phone = ""
    if raw_phone.strip():
        parsed = to_e164_loose(raw_phone)
        if not parsed["ok"]:
            _fail(parsed["error"])
        phone = parsed["phone"]
    return json_response(
        await InboundTextsRepo(db).list(
            phone=phone, page=query.page, limit=query.limit
        )
    )


@operator_router.get("/api/metrics/latency")
async def latency_metrics(db: Any = Depends(get_db)) -> Response:
    return json_response(await LatencyMetricsRepo(db).get_latency())


@operator_router.get("/api/shift")
async def shift_summary(
    query: ShiftQuery = query_model(ShiftQuery),
    db: Any = Depends(get_db),
) -> Response:
    range_name = query.range or "today"
    calls = await CallLogsRepo(db).list(page=1, limit=200)
    booked = sum(1 for c in calls if c.get("outcome") == "booked")
    talk_minutes = round(
        sum(int(c.get("duration_seconds") or 0) for c in calls) / 60, 2
    )
    return json_response(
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


@operator_router.get("/api/settings")
async def get_voice_settings(
    request: Request, db: Any = Depends(get_db)
) -> Response:
    env = get_env(request)
    state = await get_gates(db)
    return json_response(
        {
            "settings": await get_settings(db, env),
            "voices": catalog_voices(state["bangla_unlocked"]),
            "voice_models": catalog_models(),
            "slot_value_usd": await get_slot_value_usd(db),
            "gates": state,
        }
    )


@operator_router.post("/api/settings")
async def post_voice_settings(
    request: Request,
    body: SettingsPatchBody = json_body(SettingsPatchBody),
    db: Any = Depends(get_db),
) -> Response:
    env = get_env(request)
    raw = body.model_dump(exclude_unset=True)
    slot_value = raw.pop("slot_value_usd", None) if "slot_value_usd" in raw else None
    patch = {k: raw[k] for k in SETTING_KEYS if k in raw}
    if patch.get("vad_end_sensitivity"):
        patch["vad_end_sensitivity"] = str(patch["vad_end_sensitivity"]).upper()
    if patch.get("voice_engine") is not None:
        patch["voice_engine"] = str(patch["voice_engine"]).strip().lower()
    if patch.get("voice_model") is not None:
        patch["voice_model"] = str(patch["voice_model"]).strip()
    state = await get_gates(db)
    voices = catalog_voices(state["bangla_unlocked"])
    if patch.get("voice") and not any(v["id"] == patch["voice"] for v in voices):
        _fail(f"Unknown voice {patch['voice']}")
    if patch.get("market"):
        patch["market"] = normalize_market(str(patch["market"]))
        if not patch.get("timezone"):
            patch["timezone"] = _default_timezone(patch["market"])
    blocked = await bangla_blocked(env, patch.get("language"), patch.get("market"))
    if blocked:
        _fail(blocked, 403)
    settings = await update_settings(db, env, patch)
    if "slot_value_usd" in raw or slot_value is not None:
        await set_slot_value_usd(db, slot_value)
    return json_response(
        {
            "settings": settings,
            "voices": voices,
            "voice_models": catalog_models(),
            "slot_value_usd": await get_slot_value_usd(db),
            "gates": await get_gates(db),
        }
    )


@operator_router.post("/api/sandbox/token")
async def sandbox_token(
    request: Request,
    _: None = Depends(_livekit_configured_400),
    __: None = Depends(_agent_registered),
    body: SandboxTokenBody = json_body(SandboxTokenBody),
) -> Response:
    env = get_env(request)
    raw = body.model_dump()
    blocked = await bangla_blocked(env, body.language, body.market)
    if blocked:
        _fail(blocked, 403)
    try:
        resolved = await resolve_dispatch_profile(env, raw)
    except ValueError as err:
        _fail(error_text(err))
    lk_url, key, secret = lk_creds(env)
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
                    "lead_name": body.lead_name or "there",
                    "company_profile_id": resolved["profile"]["id"],
                    "requested_service": resolved["requested_service"],
                    "hello_test": bool(body.hello_test),
                    "language": body.language or "",
                    "market": body.market or "",
                }
            ),
        )
        return json_response(
            {"url": lk_url, "token": token, "room": room_name, "identity": identity}
        )
    except Exception as err:
        _fail(f"Sandbox session failed: {error_text(err)}", 500)


router.include_router(machine_router)
router.include_router(drop_router)
router.include_router(operator_router)
