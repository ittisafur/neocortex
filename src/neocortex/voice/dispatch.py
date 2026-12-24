"""LiveKit outbound dispatch via Twirp REST + hand-rolled JWT.

`livekit-server-sdk` does not run on Pyodide Workers — RoomService and
AgentDispatch are called with `workers.fetch` against LIVEKIT_URL
(wss→https) and `Authorization: Bearer <jwt>` from `livekit_jwt`.

LIVE-VERIFY (REST paths — confirmed against LiveKit docs 2026-10; re-check
if CreateRoom / CreateDispatch fail in staging):

  POST {base}/twirp/livekit.RoomService/CreateRoom
       body: { name, emptyTimeout, maxParticipants [, egress] }
  POST {base}/twirp/livekit.RoomService/ListRooms
       body: { names?: string[] }  # empty/omitted = all
  POST {base}/twirp/livekit.RoomService/DeleteRoom
       body: { room }
  POST {base}/twirp/livekit.RoomService/UpdateRoomMetadata
       body: { room, metadata }
  POST {base}/twirp/livekit.RoomService/ListParticipants
       body: { room }
  POST {base}/twirp/livekit.RoomService/RemoveParticipant
       body: { room, identity }
  POST {base}/twirp/livekit.AgentDispatchService/CreateDispatch
       body: { agent_name, room, metadata? }
       # GUESS: proto JSON may accept agentName (camelCase) — we send
       # snake_case per LiveKit agent-dispatch curl examples.

Egress on CreateRoom is best-effort: if R2 is configured we attach a
minimal room-composite + auto-participant file egress; on failure we
retry CreateRoom without egress (mirrors sales-agent createMediaRoom).
"""

from __future__ import annotations

import json
import random
from typing import Any

from workers import fetch

from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.session import Database
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.obs import error_text
from pydantic import ValidationError

from neocortex.voice.livekit_jwt import room_admin_token
from neocortex.voice.phone import to_e164
from neocortex.voice.schemas import LiveKitParticipant, LiveKitRoom

# ---------------------------------------------------------------------------
# Env / URL helpers
# ---------------------------------------------------------------------------


def configured(value: str | None) -> bool:
    if not value:
        return False
    lowered = value.lower()
    return (
        "xxxx" not in lowered
        and not value.startswith("wss://your-")
        and "+1XXXXXXXXXX" not in value
    )


def lk_creds(env: Any) -> tuple[str, str, str]:
    return (
        getattr(env, "LIVEKIT_URL", None) or "",
        getattr(env, "LIVEKIT_API_KEY", None) or "",
        getattr(env, "LIVEKIT_API_SECRET", None) or "",
    )


def lk_http_base(livekit_url: str) -> str:
    """Convert wss://host → https://host (strip trailing slash)."""
    url = (livekit_url or "").strip().rstrip("/")
    if url.startswith("wss://"):
        url = "https://" + url[len("wss://") :]
    elif url.startswith("ws://"):
        url = "http://" + url[len("ws://") :]
    return url


def agent_name(env: Any) -> str:
    return getattr(env, "AGENT_NAME", None) or "outbound-caller"


def r2_configured(env: Any) -> bool:
    return all(
        configured(getattr(env, name, None) or "")
        for name in (
            "R2_ACCESS_KEY_ID",
            "R2_SECRET_ACCESS_KEY",
            "R2_ENDPOINT",
            "R2_BUCKET",
        )
    )


def mix_key(room_name: str) -> str:
    return f"calls/{room_name}/mix.ogg"


def room_egress_config(env: Any, room_name: str) -> dict[str, Any] | None:
    """Best-effort RoomEgress JSON for CreateRoom (OGG → R2/S3).

    LIVE-VERIFY: field names follow LiveKit proto JSON (camelCase nested
    fileOutputs / s3). If egress fails at runtime we fall back to plain
    CreateRoom.
    """
    if not r2_configured(env):
        return None
    s3 = {
        "accessKey": getattr(env, "R2_ACCESS_KEY_ID", "") or "",
        "secret": getattr(env, "R2_SECRET_ACCESS_KEY", "") or "",
        "endpoint": getattr(env, "R2_ENDPOINT", "") or "",
        "bucket": getattr(env, "R2_BUCKET", None) or "neocortex-recordings",
        "region": "auto",
        "forcePathStyle": True,
    }

    def encoded_file(filepath: str) -> dict[str, Any]:
        return {
            "fileType": 1,  # EncodedFileType.OGG — LIVE-VERIFY numeric enum
            "filepath": filepath,
            "disableManifest": True,
            "s3": s3,
        }

    return {
        "participant": {
            "fileOutputs": [
                encoded_file("calls/{room_name}/{publisher_identity}.ogg")
            ]
        },
        "room": {
            "roomName": room_name,
            "audioOnly": True,
            "fileOutputs": [encoded_file(mix_key(room_name))],
        },
    }


# ---------------------------------------------------------------------------
# Twirp client
# ---------------------------------------------------------------------------


class LiveKitHttpError(RuntimeError):
    def __init__(self, status: int, body: str, path: str) -> None:
        super().__init__(f"LiveKit {path} HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body
        self.path = path


async def _twirp(
    env: Any,
    service_method: str,
    body: dict[str, Any],
    *,
    room: str = "",
) -> dict[str, Any]:
    """POST JSON to `/twirp/{service_method}` with roomAdmin JWT."""
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        raise RuntimeError("LiveKit credentials not configured")
    base = lk_http_base(lk_url)
    path = f"/twirp/{service_method}"
    token = room_admin_token(key, secret, room=room)
    res = await fetch(
        f"{base}{path}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        body=json.dumps(body),
    )
    text = await res.text()
    if not (200 <= res.status < 300):
        raise LiveKitHttpError(res.status, text, path)
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


async def create_room(
    env: Any,
    room_name: str,
    *,
    empty_timeout: int = 45,
    max_participants: int = 5,
    with_egress: bool = True,
) -> dict[str, Any]:
    """CreateMediaRoom port — egress optional/best-effort."""
    body: dict[str, Any] = {
        "name": room_name,
        "emptyTimeout": empty_timeout,
        "maxParticipants": max_participants,
    }
    egress = room_egress_config(env, room_name) if with_egress else None
    if egress:
        body["egress"] = egress
        try:
            return await _twirp(env, "livekit.RoomService/CreateRoom", body)
        except Exception as err:
            try:
                db = Database(env.DB)
                await ErrorLogsRepo(db).create(
                    source="worker",
                    message=f"createRoom with egress failed: {error_text(err)}",
                    detail=f"room={room_name}",
                    level="warning",
                )
            except Exception:
                pass
            body.pop("egress", None)
    return await _twirp(env, "livekit.RoomService/CreateRoom", body)


async def create_agent_dispatch(
    env: Any, room_name: str, metadata: str, *, agent: str | None = None
) -> dict[str, Any]:
    name = agent or agent_name(env)
    return await _twirp(
        env,
        "livekit.AgentDispatchService/CreateDispatch",
        {
            "agent_name": name,
            "room": room_name,
            "metadata": metadata or "",
        },
        room=room_name,
    )


async def list_rooms(env: Any, names: list[str] | None = None) -> list[dict[str, Any]]:
    body: dict[str, Any] = {}
    if names:
        body["names"] = names
    data = await _twirp(env, "livekit.RoomService/ListRooms", body)
    rooms = data.get("rooms") or []
    raw_rooms = list(rooms) if isinstance(rooms, list) else []
    out: list[dict[str, Any]] = []
    for room in raw_rooms:
        if not isinstance(room, dict):
            out.append(room)
            continue
        try:
            parsed = LiveKitRoom.model_validate(room)
        except ValidationError:
            parsed = LiveKitRoom(
                name=str(room.get("name") or ""),
                metadata=room.get("metadata"),
                numParticipants=room.get("numParticipants"),
                num_participants=room.get("num_participants"),
            )
        merged = dict(room)
        merged["name"] = parsed.name
        merged["metadata"] = parsed.metadata
        merged["numParticipants"] = parsed.numParticipants
        merged["num_participants"] = parsed.num_participants
        out.append(merged)
    return out


async def delete_room(env: Any, room_name: str) -> None:
    await _twirp(
        env,
        "livekit.RoomService/DeleteRoom",
        {"room": room_name},
        room=room_name,
    )


async def update_room_metadata(env: Any, room_name: str, metadata: str) -> None:
    await _twirp(
        env,
        "livekit.RoomService/UpdateRoomMetadata",
        {"room": room_name, "metadata": metadata},
        room=room_name,
    )


async def list_participants(env: Any, room_name: str) -> list[dict[str, Any]]:
    data = await _twirp(
        env,
        "livekit.RoomService/ListParticipants",
        {"room": room_name},
        room=room_name,
    )
    parts = data.get("participants") or []
    raw_parts = list(parts) if isinstance(parts, list) else []
    out: list[dict[str, Any]] = []
    for part in raw_parts:
        if not isinstance(part, dict):
            out.append(part)
            continue
        try:
            parsed = LiveKitParticipant.model_validate(part)
        except ValidationError:
            parsed = LiveKitParticipant(
                identity=str(part.get("identity") or ""),
                name=str(part.get("name") or ""),
                tracks=part.get("tracks") if isinstance(part.get("tracks"), list) else [],
            )
        merged = dict(part)
        merged["identity"] = parsed.identity
        merged["name"] = parsed.name
        merged["tracks"] = parsed.tracks
        out.append(merged)
    return out


async def remove_participant(env: Any, room_name: str, identity: str) -> None:
    await _twirp(
        env,
        "livekit.RoomService/RemoveParticipant",
        {"room": room_name, "identity": identity},
        room=room_name,
    )


# ---------------------------------------------------------------------------
# Profile + dispatch
# ---------------------------------------------------------------------------


def default_service_name(profile: dict[str, Any], requested: str | None = None) -> str:
    wanted = str(requested or "").strip()
    services = profile.get("services") or []
    if wanted:
        for item in services:
            if isinstance(item, dict) and str(item.get("name") or "").lower() == wanted.lower():
                return str(item["name"])
        return wanted
    if services and isinstance(services[0], dict) and services[0].get("name"):
        return str(services[0]["name"])
    return str(profile.get("name") or "")


async def resolve_dispatch_profile(
    env: Any, body: dict[str, Any]
) -> dict[str, Any]:
    """Return `{profile, requested_service}` or raise ValueError."""
    profile_id = str(body.get("company_profile_id") or "").strip()
    if not profile_id:
        raise ValueError("company_profile_id is required")
    profile = await ProfilesRepo(Database(env.DB)).get(profile_id)
    if not profile:
        raise ValueError("unknown company profile")
    requested = body.get("requested_service") or body.get("service_type")
    return {
        "profile": profile,
        "requested_service": default_service_name(profile, requested),
    }


async def _enforce_call_gate(
    env: Any, body: dict[str, Any], phone: str, *, staff_call: bool
) -> None:
    """Every outbound AI call funnels through here (task create, dial, direct
    dispatch, redial), so the compliance gate lives in one place. Business
    context and consent come from the body, else from the linked call task."""
    from neocortex.scout.compliance import assert_can_ai_call

    business_id = str(body.get("business_id") or "")
    consent_ref = str(body.get("consent_ref") or "")
    task_id = str(body.get("call_task_id") or "")
    # Dial passes the claimed row's own values, including empty ones. Re-read
    # the task only when the caller omitted those keys.
    if task_id and ("business_id" not in body or "consent_ref" not in body):
        task = await CallTasksRepo(Database(env.DB)).get(task_id)
        if task:
            if "business_id" not in body:
                business_id = str(task.get("business_id") or "")
            if "consent_ref" not in body:
                consent_ref = str(task.get("consent_ref") or "")
    await assert_can_ai_call(
        env,
        phone=phone,
        business_id=business_id,
        consent_ref=consent_ref,
        staff_call=staff_call,
    )


async def dispatch_outbound_call(
    env: Any, body: dict[str, Any], *, staff_call: bool = False, placed_by: str = ""
) -> dict[str, Any]:
    """Port of sales-agent `dispatchOutboundCall`.

    `staff_call` and `placed_by` come from the session, never from `body`, so
    a caller cannot claim them.

    Returns `{status, room, phone, attempt}`. Raises ValueError for
    validation / profile errors; other failures propagate.
    """
    parsed = to_e164(body.get("phone"))
    if not parsed["ok"]:
        raise ValueError(parsed["error"])
    phone = parsed["phone"]
    resolved = await resolve_dispatch_profile(env, body)
    await _enforce_call_gate(env, body, phone, staff_call=staff_call)
    attempt = max(1, int(body.get("attempt") or 1))
    room_name = f"call-{phone.replace('+', '')}-{random.randint(1000, 9999)}"
    metadata = json.dumps(
        {
            "phone_number": phone,
            "lead_name": body.get("lead_name") or "there",
            "company_profile_id": resolved["profile"]["id"],
            "requested_service": resolved["requested_service"],
            "system_prompt": body.get("system_prompt"),
            "attempt": attempt,
            "hello_test": bool(body.get("hello_test")),
            "language": body.get("language") or "",
            "market": body.get("market") or "",
            "call_opener": body.get("call_opener") or "",
            "messaging_angle": body.get("messaging_angle") or "",
            "pain_points": body.get("pain_points") or [],
            "qualification_questions": body.get("qualification_questions") or [],
            "company_name": body.get("company_name") or "",
            "scout_handoff_id": body.get("scout_handoff_id") or "",
            "call_task_id": body.get("call_task_id") or "",
        }
    )
    await create_room(env, room_name)
    await create_agent_dispatch(env, room_name, metadata)
    db = Database(env.DB)
    try:
        await CallLogsRepo(db).create(
            phone_number=phone,
            lead_name=str(body.get("lead_name") or ""),
            outcome="",
            reason="dialing",
            room=room_name,
        )
    except Exception:
        pass
    try:
        await ErrorLogsRepo(db).create(
            source="worker",
            message=f"Call dispatched to {phone}",
            detail=f"room={room_name} attempt={attempt} by={placed_by or 'system'}",
            level="info",
        )
    except Exception:
        pass
    return {
        "status": "dispatched",
        "room": room_name,
        "phone": phone,
        "attempt": attempt,
    }


async def livekit_agent_ready(env: Any) -> dict[str, Any]:
    """Best-effort readiness — ListRooms + LIVEKIT_AGENT_ID presence."""
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return {"registered": False, "status": "livekit credentials missing"}
    try:
        await list_rooms(env)
    except Exception as err:
        return {"registered": False, "status": f"livekit unreachable: {error_text(err)}"}
    if not getattr(env, "LIVEKIT_AGENT_ID", None):
        return {"registered": False, "status": "LIVEKIT_AGENT_ID not set"}
    # Cloud GetAgent is best-effort; id + reachable LiveKit is enough.
    return {"registered": True, "status": "configured"}


async def count_active_rooms(env: Any) -> dict[str, Any]:
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return {"active_calls": 0, "rooms": []}
    try:
        all_rooms = await list_rooms(env)
        rooms = []
        for room in all_rooms:
            name = str(room.get("name") or "")
            n = int(room.get("numParticipants") or room.get("num_participants") or 0)
            if name.startswith(("call-", "sandbox-")) and n > 0:
                rooms.append({"name": name, "participants": n})
        return {"active_calls": len(rooms), "rooms": rooms}
    except Exception:
        return {"active_calls": 0, "rooms": []}


async def list_live_call_rooms(env: Any) -> list[dict[str, Any]]:
    """All call-/sandbox- LiveKit rooms (including empty) for the dial desk.

    Includes rooms with zero participants so a just-dispatched dial shows up
    before the agent joins. Enriches with phone + lead from room metadata.
    """
    lk_url, key, secret = lk_creds(env)
    if not all(configured(v) for v in (lk_url, key, secret)):
        return []
    try:
        all_rooms = await list_rooms(env)
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for room in all_rooms:
        name = str(room.get("name") or "")
        if not name.startswith(("call-", "sandbox-")):
            continue
        n = int(room.get("numParticipants") or room.get("num_participants") or 0)
        meta: dict[str, Any] = {}
        raw_meta = room.get("metadata")
        if isinstance(raw_meta, str) and raw_meta.strip():
            try:
                parsed = json.loads(raw_meta)
                if isinstance(parsed, dict):
                    meta = parsed
            except (TypeError, ValueError):
                meta = {}
        phone = str(meta.get("phone_number") or "")
        if not phone and name.startswith("call-"):
            parts = name.split("-")
            if len(parts) >= 2 and parts[1].isdigit():
                phone = f"+{parts[1]}"
        out.append(
            {
                "room": name,
                "phone": phone,
                "lead_name": str(meta.get("lead_name") or ""),
                "participants": n,
                "attempt": int(meta.get("attempt") or 1),
                "operator_drop": bool(meta.get("operator_drop")),
            }
        )
    out.sort(key=lambda r: r["room"])
    return out
