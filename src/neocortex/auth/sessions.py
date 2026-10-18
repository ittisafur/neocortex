"""Session token + expiry helpers — pure stdlib, no I/O.

See `neocortex.auth` package docstring for why this stays stdlib-only. Actual
persistence lives in `neocortex.db.repos.sessions.SessionsRepo`; this module
only computes tokens and timestamps.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 30  # 30 days


def generate_token() -> str:
    """Generate a new opaque, URL-safe session token."""
    return secrets.token_urlsafe(32)


def new_expiry(seconds: int = SESSION_MAX_AGE_SECONDS, *, now: datetime | None = None) -> str:
    """Return an ISO8601 UTC timestamp `seconds` in the future."""
    now = now or datetime.now(timezone.utc)
    return (now + timedelta(seconds=seconds)).isoformat()


def is_expired(expires_at: str, *, now: datetime | None = None) -> bool:
    """Return True if the ISO8601 UTC timestamp `expires_at` is in the past.

    Treats unparsable timestamps as expired (fail closed).
    """
    now = now or datetime.now(timezone.utc)
    try:
        expiry = datetime.fromisoformat(expires_at)
    except (ValueError, TypeError):
        return True
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry <= now
