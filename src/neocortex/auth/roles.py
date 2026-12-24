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

# Owner inbox (voice desk notify fallback) and the one address reserved for
# the superadmin account. It is NOT an authorization grant on its own: see
# `is_superadmin` / `is_reserved_superadmin_email`.
SUPERADMIN_EMAIL = "me@ittisafur.com"


def normalize_email(email: str | None) -> str:
    """Canonical form for storing and looking up user emails (trim + lowercase)."""
    return str(email or "").strip().lower()


def is_reserved_superadmin_email(email: str | None) -> bool:
    """True when `email` is SUPERADMIN_EMAIL in any case / surrounding whitespace.

    Only used where an email has to be classified *before* a stored role
    exists or can be trusted: seeding (operator-authenticated via
    SEED_ADMIN_PASSWORD) and refusing to let non-superadmins create an account
    with the reserved address. Never use it to authorize a request.
    """
    return normalize_email(email) == SUPERADMIN_EMAIL


def is_demo(role: str | None) -> bool:
    return role == ROLE_DEMO


def is_adminish(role: str | None) -> bool:
    return role in (ROLE_ADMIN, ROLE_SUPERADMIN)


def is_staff(user: dict[str, Any] | None) -> bool:
    """A signed-in person who works here: anyone but a demo account.

    `None` is a machine token. Older accounts carry roles outside `ALL_ROLES`
    (e.g. `seller`), so this excludes demo instead of listing roles.
    """
    return user is not None and not is_demo(user.get("role"))


def is_superadmin(role: str | None) -> bool:
    """Authorization check: True only when the *stored* role is superadmin.

    This used to also return True for any user whose email matched
    SUPERADMIN_EMAIL case-insensitively. Because emails were not normalized on
    create, an admin could create `ME@...` (a distinct row) and get superadmin
    rights through the email match. Authorization now relies on the role
    column alone; the reserved address is mapped to the role at seed time and
    by migration 0008.
    """
    return role == ROLE_SUPERADMIN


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
