"""Per-provider daily usage tracking against the `provider_usage` D1 table.

Only this module (within `neocortex.llm`, besides `routes.py`) knows about
D1 — see the package docstring in `neocortex.llm.__init__`. Everything here
is written against the small async `db` interface implemented by
`neocortex.db.d1.D1` (`all`, `first`, `run`), so tests can pass a plain-Python
fake instead of a real Pyodide D1 binding. No `workers`/`js` import here;
no third-party HTTP client either — this module never calls a provider, it
only records/reads usage rows.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Protocol


class _D1Like(Protocol):
    """Structural interface this module needs from a D1 binding — matches
    `neocortex.db.d1.D1`. Lets tests supply a plain-Python fake."""

    async def all(self, sql: str, *params: Any) -> list[dict]: ...

    async def first(self, sql: str, *params: Any) -> dict | None: ...

    async def run(self, sql: str, *params: Any) -> dict: ...


async def record_usage(
    db: _D1Like,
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
    await db.run(
        """
        INSERT INTO provider_usage
            (id, provider, operation, credits_used, estimated_cost_usd, meta_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        row_id,
        provider,
        operation,
        credits,
        cost_usd,
        json.dumps(meta or {}),
        created_at,
    )


async def usage_today(db: _D1Like, provider: str) -> dict:
    """Sum today's (UTC) credits_used and estimated_cost_usd for `provider`."""
    today = datetime.now(timezone.utc).date().isoformat()
    rows = await db.all(
        """
        SELECT credits_used, estimated_cost_usd
        FROM provider_usage
        WHERE provider = ? AND created_at LIKE ?
        """,
        provider,
        f"{today}%",
    )
    credits = sum(row.get("credits_used", 0) or 0 for row in rows)
    cost_usd = sum(row.get("estimated_cost_usd", 0) or 0 for row in rows)
    return {"credits": float(credits), "cost_usd": float(cost_usd)}


async def has_budget(db: _D1Like, provider: str, daily_cap_credits: float | None) -> bool:
    """True if `provider` has remaining budget today.

    Always True when `daily_cap_credits` is None (unlimited/not tracked).
    """
    if daily_cap_credits is None:
        return True
    today = await usage_today(db, provider)
    return today["credits"] < daily_cap_credits
