from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from api_client import _MEM, TOOL_TIMEOUT_SECONDS, worker_configured, worker_request


def init_db() -> None:
    if not worker_configured():
        print("WARN WORKER_URL not set — using in-memory store")


async def log_error(source: str, message: str, detail: str = "", level: str = "error") -> None:
    row = {
        "source": source,
        "level": level,
        "message": message[:500],
        "detail": (detail or "")[:2000],
    }
    if not worker_configured():
        _MEM["error_logs"].insert(0, {"id": str(uuid.uuid4()), **row, "timestamp": datetime.now().isoformat()})
        return
    try:
        await worker_request("POST", "/internal/errors", row)
    except Exception:
        _MEM["error_logs"].insert(0, {"id": str(uuid.uuid4()), **row, "timestamp": datetime.now().isoformat()})


async def insert_appointment(
    name: str,
    phone: str,
    date: str,
    time: str,
    service: str,
    timezone: str = "",
) -> str:
    if not worker_configured():
        full_id = str(uuid.uuid4())
        _MEM["appointments"].append(
            {
                "id": full_id,
                "name": name,
                "phone": phone,
                "date": date,
                "time": time,
                "service": service,
                "timezone": timezone or None,
                "status": "booked",
                "created_at": datetime.now().isoformat(),
            }
        )
        return full_id[:8].upper()
    data = await worker_request(
        "POST",
        "/internal/appointments",
        {"name": name, "phone": phone, "date": date, "time": time, "service": service, "timezone": timezone},
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    return str(data["booking_id"])


async def check_slot(date: str, time: str) -> bool:
    if not worker_configured():
        return not any(
            a["date"] == date and a["time"] == time and a.get("status") == "booked"
            for a in _MEM["appointments"]
        )
    data = await worker_request(
        "POST", "/internal/appointments/check", {"date": date, "time": time}, timeout=TOOL_TIMEOUT_SECONDS
    )
    return bool(data.get("available"))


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


def _resolve_zone(timezone: str = "", market: str = "us") -> str:
    raw = (timezone or "").strip()
    if not raw:
        return "Asia/Dhaka" if str(market).lower() == "bd" else "America/Chicago"
    mapped = _ZONE_ALIASES.get(raw.lower())
    if mapped:
        return mapped
    return raw if "/" in raw else ("Asia/Dhaka" if str(market).lower() == "bd" else "America/Chicago")


async def get_next_available(date: str, time: str, timezone: str = "", market: str = "us") -> str:
    if not worker_configured():
        end_hour = 21 if str(market).lower() == "bd" else 18
        try:
            zone = ZoneInfo(_resolve_zone(timezone, market))
        except Exception:
            zone = ZoneInfo("UTC")
        try:
            dt = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=zone)
        except ValueError:
            dt = datetime.now(zone).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        for _ in range(7 * 24):
            dt += timedelta(hours=1)
            local = dt.astimezone(zone)
            if 9 <= local.hour < end_hour:
                if await check_slot(local.strftime("%Y-%m-%d"), local.strftime("%H:%M")):
                    return f"{local.strftime('%Y-%m-%d')} at {local.strftime('%H:%M')}"
        return "no open slots found in the next 7 days"
    data = await worker_request(
        "POST",
        "/internal/appointments/next",
        {"date": date, "time": time, "timezone": timezone, "market": market},
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    return str(data.get("next") or "no open slots found in the next 7 days")


async def log_call(
    phone_number: str,
    lead_name: Optional[str],
    outcome: str,
    reason: str,
    duration_seconds: int,
    transcript: str = "",
    room: str = "",
    call_task_id: str = "",
) -> None:
    payload = {
        "phone_number": phone_number,
        "lead_name": lead_name,
        "outcome": outcome,
        "reason": reason,
        "duration_seconds": duration_seconds,
        "transcript": transcript or "",
        "room": room or "",
        "call_task_id": call_task_id or "",
    }
    if not worker_configured():
        _MEM["call_logs"].insert(0, {"id": str(uuid.uuid4()), **payload, "timestamp": datetime.now().isoformat()})
        return
    await worker_request("POST", "/internal/calls", payload)
