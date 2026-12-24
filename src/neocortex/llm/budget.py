"""Per-provider daily usage tracking against the `provider_usage` table.

Callers pass a `Database`. No `workers`/`js` import here; no third-party
HTTP client either — this module never calls a provider, it only
records/reads usage rows.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from neocortex.db.models import ProviderUsage
from neocortex.db.session import Database


def _database(db: Any) -> Database:
    return db if isinstance(db, Database) else Database(db)


async def record_usage(
    db: Any,
    *,
    provider: str,
    operation: str,
    credits: float = 0,
    cost_usd: float = 0,
    meta: dict | None = None,
) -> None:
    """Insert one `provider_usage` row for a single provider call."""
    row_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()
    database = _database(db)
    with database.session() as session:
        session.add(
            ProviderUsage(
                id=row_id,
                provider=provider,
                operation=operation,
                credits_used=credits,
                estimated_cost_usd=cost_usd,
                meta_json=json.dumps(meta or {}),
                created_at=created_at,
            )
        )


async def usage_today(db: Any, provider: str) -> dict:
    """Sum today's (UTC) credits_used and estimated_cost_usd for `provider`."""
    totals = await usage_today_for(db, [provider])
    return totals.get(provider, {"credits": 0.0, "cost_usd": 0.0})


async def usage_today_for(db: Any, providers: list[str]) -> dict[str, dict]:
    """Today's usage for each provider in one grouped query."""
    today = datetime.now(timezone.utc).date().isoformat()
    usage = {provider: {"credits": 0.0, "cost_usd": 0.0} for provider in providers}
    if not providers:
        return usage
    database = _database(db)
    with database.session() as session:
        rows = session.execute(
            select(
                ProviderUsage.provider,
                func.coalesce(func.sum(ProviderUsage.credits_used), 0),
                func.coalesce(func.sum(ProviderUsage.estimated_cost_usd), 0),
            )
            .where(
                ProviderUsage.provider.in_(providers),
                ProviderUsage.created_at.like(f"{today}%"),
            )
            .group_by(ProviderUsage.provider)
        ).all()
    for provider, credits, cost_usd in rows:
        usage[str(provider)] = {
            "credits": float(credits or 0),
            "cost_usd": float(cost_usd or 0),
        }
    return usage


async def has_budget(db: Any, provider: str, daily_cap_credits: float | None) -> bool:
    """True if `provider` has remaining budget today.

    Always True when `daily_cap_credits` is None (unlimited/not tracked).
    """
    if daily_cap_credits is None:
        return True
    today = await usage_today(db, provider)
    return today["credits"] < daily_cap_credits
