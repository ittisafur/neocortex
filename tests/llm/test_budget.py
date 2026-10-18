"""Tests for `neocortex.llm.budget` against a hand-written `FakeD1` — no real
D1 binding, no Pyodide, no `workers`/`js` imports."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from neocortex.llm.budget import has_budget, record_usage, usage_today


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`, implementing just
    enough of `all`/`first`/`run` to serve the exact queries `budget.py`
    issues against the `provider_usage` table."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def run(self, sql: str, *params: Any) -> dict:
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("INSERT INTO PROVIDER_USAGE"):
            row_id, provider, operation, credits, cost_usd, meta_json, created_at = params
            self.rows.append(
                {
                    "id": row_id,
                    "provider": provider,
                    "operation": operation,
                    "credits_used": credits,
                    "estimated_cost_usd": cost_usd,
                    "meta_json": meta_json,
                    "created_at": created_at,
                }
            )
            return {"changes": 1, "last_row_id": None}
        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT CREDITS_USED, ESTIMATED_COST_USD"):
            provider, created_at_like = params
            prefix = created_at_like.rstrip("%")
            return [
                row
                for row in self.rows
                if row["provider"] == provider and row["created_at"].startswith(prefix)
            ]
        raise NotImplementedError(f"FakeD1.all doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        raise NotImplementedError("budget.py never calls db.first()")


def _today_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _yesterday_iso() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()


@pytest.mark.asyncio
async def test_record_usage_inserts_a_well_formed_row():
    db = FakeD1()

    await record_usage(
        db,
        provider="deepseek",
        operation="analysis",
        credits=1.5,
        cost_usd=0.002,
        meta={"task": "analysis"},
    )

    assert len(db.rows) == 1
    row = db.rows[0]
    assert row["provider"] == "deepseek"
    assert row["operation"] == "analysis"
    assert row["credits_used"] == 1.5
    assert row["estimated_cost_usd"] == 0.002
    assert json.loads(row["meta_json"]) == {"task": "analysis"}
    assert len(row["id"]) == 32  # uuid4().hex
    # created_at parses back as a real ISO timestamp.
    datetime.fromisoformat(row["created_at"])


@pytest.mark.asyncio
async def test_record_usage_defaults_meta_to_empty_dict():
    db = FakeD1()

    await record_usage(db, provider="workers-ai", operation="embedding")

    assert json.loads(db.rows[0]["meta_json"]) == {}
    assert db.rows[0]["credits_used"] == 0
    assert db.rows[0]["estimated_cost_usd"] == 0


@pytest.mark.asyncio
async def test_usage_today_sums_only_todays_rows_for_the_given_provider():
    db = FakeD1()
    db.rows = [
        {"provider": "deepseek", "credits_used": 1.0, "estimated_cost_usd": 0.01, "created_at": _today_iso()},
        {"provider": "deepseek", "credits_used": 2.5, "estimated_cost_usd": 0.02, "created_at": _today_iso()},
        # Yesterday — must be excluded.
        {"provider": "deepseek", "credits_used": 100.0, "estimated_cost_usd": 9.0, "created_at": _yesterday_iso()},
        # Different provider, today — must be excluded.
        {"provider": "gemini", "credits_used": 5.0, "estimated_cost_usd": 0.5, "created_at": _today_iso()},
    ]

    result = await usage_today(db, "deepseek")

    assert result == {"credits": 3.5, "cost_usd": 0.03}


@pytest.mark.asyncio
async def test_usage_today_returns_zeros_for_provider_with_no_rows():
    db = FakeD1()

    result = await usage_today(db, "deepseek")

    assert result == {"credits": 0.0, "cost_usd": 0.0}


@pytest.mark.asyncio
async def test_has_budget_true_when_cap_is_none():
    db = FakeD1()

    assert await has_budget(db, "deepseek", None) is True


@pytest.mark.asyncio
async def test_has_budget_true_when_under_cap():
    db = FakeD1()
    await record_usage(db, provider="deepseek", operation="analysis", credits=1.0)

    assert await has_budget(db, "deepseek", daily_cap_credits=5.0) is True


@pytest.mark.asyncio
async def test_has_budget_false_when_at_or_over_cap():
    db = FakeD1()
    await record_usage(db, provider="deepseek", operation="analysis", credits=5.0)

    assert await has_budget(db, "deepseek", daily_cap_credits=5.0) is False


@pytest.mark.asyncio
async def test_record_usage_then_usage_today_round_trip():
    db = FakeD1()

    await record_usage(db, provider="openrouter", operation="dossier", credits=0.3, cost_usd=0.0)
    await record_usage(db, provider="openrouter", operation="dossier", credits=0.2, cost_usd=0.0)

    result = await usage_today(db, "openrouter")

    assert result["credits"] == pytest.approx(0.5)
