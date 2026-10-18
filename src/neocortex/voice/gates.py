"""Bangla unlock gates — minimal port of sales-agent `src/gates.ts`."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo

GATE_IDS = ("en_hello", "en_booking", "bn_hello")

_GATE_KEYS: dict[str, dict[str, str]] = {
    "en_hello": {"room": "gate_en_hello_room", "at": "gate_en_hello_at"},
    "en_booking": {"room": "gate_en_booking_room", "at": "gate_en_booking_at"},
    "bn_hello": {"room": "gate_bn_hello_room", "at": "gate_bn_hello_at"},
}


def is_gate_id(value: str) -> bool:
    return value in GATE_IDS


def normalize_market(value: str | None) -> str:
    return "bd" if str(value or "").lower() == "bd" else "us"


def is_bangla(language: str | None) -> bool:
    return str(language or "").lower().startswith("bn")


def wants_bangla(language: str | None = None, market: str | None = None) -> bool:
    return is_bangla(language) or normalize_market(market) == "bd"


def bangla_lock_message(state: dict[str, Any]) -> str:
    missing = [
        g["id"]
        for g in state["gates"]
        if g["id"] in ("en_hello", "en_booking") and not g["passed"]
    ]
    if not missing:
        return ""
    return f"Bangla is locked until English gates pass ({', '.join(missing)})."


async def get_gates(db: D1) -> dict[str, Any]:
    repo = RuntimeSettingsRepo(db)
    gates: list[dict[str, Any]] = []
    for gate_id in GATE_IDS:
        keys = _GATE_KEYS[gate_id]
        room = await repo.get(keys["room"])
        at = await repo.get(keys["at"])
        gates.append(
            {
                "id": gate_id,
                "passed": bool(room and at),
                "room": room or None,
                "at": at or None,
            }
        )
    by_id = {g["id"]: g for g in gates}
    return {
        "gates": gates,
        "bangla_unlocked": by_id["en_hello"]["passed"] and by_id["en_booking"]["passed"],
    }


async def report_gate(
    db: D1,
    gate: str,
    room: str,
    jake_voiced: bool,
) -> dict[str, Any]:
    """Record a gate pass. Returns `{ok, detail?, state}` like sales-agent."""
    cleaned_room = str(room or "").strip()
    if not cleaned_room:
        state = await get_gates(db)
        return {"ok": False, "detail": "room required", "state": state}
    if not jake_voiced:
        state = await get_gates(db)
        return {
            "ok": False,
            "detail": "Jake PCM was silent — gate not passed",
            "state": state,
        }
    state = await get_gates(db)
    if gate == "bn_hello" and not state["bangla_unlocked"]:
        return {
            "ok": False,
            "detail": bangla_lock_message(state) or "Bangla is locked",
            "state": state,
        }
    existing = next((g for g in state["gates"] if g["id"] == gate), None)
    if existing and existing["passed"]:
        return {"ok": True, "state": state}
    keys = _GATE_KEYS[gate]
    at = datetime.now(timezone.utc).isoformat()
    repo = RuntimeSettingsRepo(db)
    await repo.set(keys["room"], cleaned_room)
    await repo.set(keys["at"], at)
    return {"ok": True, "state": await get_gates(db)}
