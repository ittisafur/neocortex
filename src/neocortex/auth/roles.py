"""Role constants and demo-expiry helpers — pure stdlib, no I/O."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

ROLE_OPERATOR = "operator"
ROLE_ADMIN = "admin"
ROLE_SUPERADMIN = "superadmin"
ROLE_DEMO = "demo"

ALL_ROLES = frozenset({ROLE_OPERATOR, ROLE_ADMIN, ROLE_SUPERADMIN, ROLE_DEMO})

DEMO_CAMPAIGN_DAILY_LIMIT = 5
DEMO_TTL_DAYS = 90

# Hardcoded inbox / ACL bypass (same email as voice desk notify fallback).
SUPERADMIN_EMAIL = "me@ittisafur.com"


def is_demo(role: str | None) -> bool:
    return role == ROLE_DEMO


def is_adminish(role: str | None) -> bool:
    return role in (ROLE_ADMIN, ROLE_SUPERADMIN)


def is_superadmin(email: str | None = None, role: str | None = None) -> bool:
    """True when role is superadmin or email matches SUPERADMIN_EMAIL."""
    return (
        role == ROLE_SUPERADMIN
        or str(email or "").strip().lower() == SUPERADMIN_EMAIL
    )


def _parse_utc(iso: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(iso)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def utc_day_start_iso(now: datetime | None = None) -> str:
    """UTC midnight for `now` (default: current time), as ISO8601."""
    now = now or datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def demo_expires_at_iso(created_at_iso: str) -> str:
    """Return created_at + DEMO_TTL_DAYS as an ISO8601 UTC timestamp."""
    created = _parse_utc(created_at_iso) or datetime.now(timezone.utc)
    return (created + timedelta(days=DEMO_TTL_DAYS)).isoformat()


def is_demo_expired(user: dict[str, Any], now: datetime | None = None) -> bool:
    """True when role is demo and expires_at (or created_at+90d) is at or before now."""
    if not is_demo(user.get("role")):
        return False
    now = now or datetime.now(timezone.utc)
    raw = (user.get("expires_at") or "").strip()
    if not raw:
        raw = demo_expires_at_iso(user.get("created_at") or "")
    expiry = _parse_utc(raw)
    if expiry is None:
        return True
    return expiry <= now
