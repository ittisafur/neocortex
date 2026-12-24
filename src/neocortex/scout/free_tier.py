"""Hard caps that keep each lead-gen API inside its free allowance.

Call `spend` right before every billable request. The credits are booked in
`provider_usage` (operation `free_tier`) first, and a request that would pass
the cap raises `FreeTierExhausted` so the caller moves on to its next
provider. A request that then fails stays booked: providers differ on whether
they charge for errors, and overcounting can never cost money.

A cap can be changed with the variable `<PROVIDER>_CAP` (for example
`HUNTER_CAP=500` on a paid plan); `0` switches the provider off.
"""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, NamedTuple

from sqlalchemy import delete, func, insert, literal, select

from neocortex.db.models import ProviderUsage
from neocortex.db.session import Database
from neocortex.scout.enrichment.types import ProviderRotateError

LEDGER_OPERATION = "free_tier"


# Provider -> id of its last booking. Per task, so parallel runs never un-book
# each other's requests.
_latest_booking: ContextVar[dict[str, str]] = ContextVar("latest_booking", default={})

# Bad key, no credits, or not in this plan: nobody charges for these.
REFUSED = (401, 402, 403)


class FreeTier(NamedTuple):
    secret: str  # env name of the API key
    cap: float  # credits per period, in the provider's own unit
    period: str  # "day", "month" or "once"
    role: str  # "businesses", "search", "website", "email" or "verify"


FREE_TIERS: dict[str, FreeTier] = {
    "google_places": FreeTier("GOOGLE_MAPS_API_KEY", 1000, "month", "businesses"),
    "geoapify": FreeTier("GEOAPIFY_API_KEY", 3000, "day", "businesses"),
    "foursquare": FreeTier("FOURSQUARE_API_KEY", 500, "month", "businesses"),
    # US dollars.
    "apify": FreeTier("APIFY_API_TOKEN", 5, "month", "businesses"),
    # US dollars.
    "exa": FreeTier("EXA_API_KEY", 10, "month", "search"),
    "tavily": FreeTier("TAVILY_API_KEY", 1000, "month", "search"),
    "brave": FreeTier("BRAVE_API_KEY", 1000, "month", "search"),
    "serpapi": FreeTier("SERPAPI_API_KEY", 250, "month", "search"),
    "serper": FreeTier("SERPER_API_KEY", 2500, "once", "search"),
    "firecrawl": FreeTier("FIRECRAWL_API_KEY", 1000, "month", "website"),
    "hunter": FreeTier("HUNTER_API_KEY", 50, "month", "email"),
    "tomba": FreeTier("TOMBA_API_KEY", 25, "month", "email"),
    # US dollars.
    "treg": FreeTier("TREG_API_KEY", 1, "once", "email"),
    "zerobounce": FreeTier("ZEROBOUNCE_API_KEY", 100, "month", "verify"),
    "verifalia": FreeTier("VERIFALIA_USERNAME", 25, "day", "verify"),
}


class FreeTierExhausted(ProviderRotateError):
    """The provider's free allowance for this period is used up."""


def secret(env: Any, name: str) -> str:
    """A configured secret, or `""` when unset or still the example value."""
    value = str(getattr(env, name, "") or "").strip()
    return "" if value == "replace-me" else value


def is_configured(env: Any, provider: str) -> bool:
    return bool(secret(env, FREE_TIERS[provider].secret))


def cap_for(env: Any, provider: str) -> float:
    raw = str(getattr(env, f"{provider.upper()}_CAP", "") or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return FREE_TIERS[provider].cap
    # `nan` and negatives are typos, not caps.
    return value if value >= 0 else FREE_TIERS[provider].cap


def period_start(provider: str, now: datetime | None = None) -> str:
    """ISO start of the current period (UTC); `""` for one-time credit."""
    now = now or datetime.now(timezone.utc)
    period = FREE_TIERS[provider].period
    if period == "day":
        return now.strftime("%Y-%m-%d")
    if period == "month":
        return now.strftime("%Y-%m")
    return ""


async def spend(env: Any, provider: str, credits: float = 1) -> None:
    """Book `credits`, or raise `FreeTierExhausted` without booking anything."""
    cap = cap_for(env, provider)
    booking = "usage_" + uuid.uuid4().hex
    credits_f = float(credits)
    created_at = datetime.now(timezone.utc).isoformat()
    used = (
        select(func.coalesce(func.sum(ProviderUsage.credits_used), 0))
        .where(
            ProviderUsage.provider == provider,
            ProviderUsage.operation == LEDGER_OPERATION,
            ProviderUsage.created_at >= period_start(provider),
        )
        .scalar_subquery()
    )
    # One statement, so parallel workflows cannot both take the last credit.
    # The tolerance absorbs float rounding on the dollar-based caps.
    stmt = insert(ProviderUsage).from_select(
        [
            "id",
            "provider",
            "operation",
            "credits_used",
            "estimated_cost_usd",
            "meta_json",
            "created_at",
        ],
        select(
            literal(booking),
            literal(provider),
            literal(LEDGER_OPERATION),
            literal(credits_f),
            literal(0),
            literal(json.dumps({})),
            literal(created_at),
        ).where(used + credits_f <= cap + 0.000001),
    )
    db = Database(env.DB)
    with db.session() as session:
        result = session.execute(stmt)
        changes = result.rowcount
    if not changes:
        period = FREE_TIERS[provider].period
        when = "one-time" if period == "once" else f"this {period}'s"
        raise FreeTierExhausted(f"{provider}: {when} free allowance is used up")
    _latest_booking.set({**_latest_booking.get(), provider: booking})


async def void_rejected(env: Any, provider: str) -> None:
    """Un-book this task's latest request to `provider`. For requests answered
    with a `REFUSED` status: leaving them booked would use up the allowance
    before a working key is added."""
    booking = _latest_booking.get().get(provider)
    if booking:
        db = Database(env.DB)
        with db.session() as session:
            session.execute(delete(ProviderUsage).where(ProviderUsage.id == booking))
        _latest_booking.set({**_latest_booking.get(), provider: ""})
