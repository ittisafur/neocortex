"""Tests for `neocortex.llm.budget` against a sqlite-backed Database."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from neocortex.db.session import Database
from neocortex.llm.budget import has_budget, record_usage, usage_today, usage_today_for

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_llm_budget", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


class FakeDb:
    def __init__(self) -> None:
        self.engine = _support.make_engine()
        self.binding = _support.make_binding(self.engine)
        self.database = Database(self.binding)
        self._conn = self.binding._conn

    @property
    def rows(self) -> list[dict]:
        cur = self._conn.execute("SELECT * FROM provider_usage")
        return [dict(row) for row in cur.fetchall()]

    def insert_row(self, **row: object) -> None:
        self._conn.execute(
            """
            INSERT INTO provider_usage
                (id, provider, operation, credits_used, estimated_cost_usd, meta_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("id", "row"),
                row["provider"],
                row.get("operation", "analysis"),
                row.get("credits_used", 0),
                row.get("estimated_cost_usd", 0),
                row.get("meta_json", "{}"),
                row["created_at"],
            ),
        )


def _today_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _yesterday_iso() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()


@pytest.mark.asyncio
async def test_record_usage_inserts_a_well_formed_row():
    db = FakeDb()

    await record_usage(
        db.database,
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
    db = FakeDb()

    await record_usage(db.database, provider="workers-ai", operation="embedding")

    assert json.loads(db.rows[0]["meta_json"]) == {}
    assert db.rows[0]["credits_used"] == 0
    assert db.rows[0]["estimated_cost_usd"] == 0


@pytest.mark.asyncio
async def test_usage_today_sums_only_todays_rows_for_the_given_provider():
    db = FakeDb()
    db.insert_row(id="1", provider="deepseek", credits_used=1.0, estimated_cost_usd=0.01, created_at=_today_iso())
    db.insert_row(id="2", provider="deepseek", credits_used=2.5, estimated_cost_usd=0.02, created_at=_today_iso())
    # Yesterday — must be excluded.
    db.insert_row(id="3", provider="deepseek", credits_used=100.0, estimated_cost_usd=9.0, created_at=_yesterday_iso())
    # Different provider, today — must be excluded.
    db.insert_row(id="4", provider="gemini", credits_used=5.0, estimated_cost_usd=0.5, created_at=_today_iso())

    result = await usage_today(db.database, "deepseek")

    assert result == {"credits": 3.5, "cost_usd": 0.03}


@pytest.mark.asyncio
async def test_usage_today_returns_zeros_for_provider_with_no_rows():
    db = FakeDb()

    result = await usage_today(db.database, "deepseek")

    assert result == {"credits": 0.0, "cost_usd": 0.0}


@pytest.mark.asyncio
async def test_has_budget_true_when_cap_is_none():
    db = FakeDb()

    assert await has_budget(db.database, "deepseek", None) is True


@pytest.mark.asyncio
async def test_has_budget_true_when_under_cap():
    db = FakeDb()
    await record_usage(db.database, provider="deepseek", operation="analysis", credits=1.0)

    assert await has_budget(db.database, "deepseek", daily_cap_credits=5.0) is True


@pytest.mark.asyncio
async def test_has_budget_false_when_at_or_over_cap():
    db = FakeDb()
    await record_usage(db.database, provider="deepseek", operation="analysis", credits=5.0)

    assert await has_budget(db.database, "deepseek", daily_cap_credits=5.0) is False


@pytest.mark.asyncio
async def test_record_usage_then_usage_today_round_trip():
    db = FakeDb()

    await record_usage(db.database, provider="openrouter", operation="dossier", credits=0.3, cost_usd=0.0)
    await record_usage(db.database, provider="openrouter", operation="dossier", credits=0.2, cost_usd=0.0)

    result = await usage_today(db.database, "openrouter")

    assert result["credits"] == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_record_usage_leaves_unrelated_row_untouched():
    db = FakeDb()
    db.insert_row(
        id="keep",
        provider="gemini",
        credits_used=9.0,
        estimated_cost_usd=1.0,
        created_at=_today_iso(),
        meta_json='{"keep": true}',
    )
    before = dict(db._conn.execute("SELECT * FROM provider_usage WHERE id = 'keep'").fetchone())

    await record_usage(db.database, provider="deepseek", operation="analysis", credits=1.0)

    after = dict(db._conn.execute("SELECT * FROM provider_usage WHERE id = 'keep'").fetchone())
    assert after == before


@pytest.mark.asyncio
async def test_usage_today_for_groups_providers_in_one_query():
    db = FakeDb()
    db.insert_row(
        id="1",
        provider="deepseek",
        credits_used=1.5,
        estimated_cost_usd=0.01,
        created_at=_today_iso(),
    )
    db.insert_row(
        id="2",
        provider="gemini",
        credits_used=2.0,
        estimated_cost_usd=0.02,
        created_at=_today_iso(),
    )
    db.insert_row(
        id="3",
        provider="deepseek",
        credits_used=9.0,
        estimated_cost_usd=1.0,
        created_at=_yesterday_iso(),
    )
    statements: list[str] = []
    db._conn.set_trace_callback(statements.append)

    result = await usage_today_for(db.database, ["deepseek", "gemini", "openrouter"])

    db._conn.set_trace_callback(None)
    selects = [
        sql
        for sql in statements
        if "provider_usage" in sql.lower() and sql.lstrip().lower().startswith("select")
    ]
    assert len(selects) == 1
    assert result["deepseek"] == {"credits": 1.5, "cost_usd": 0.01}
    assert result["gemini"] == {"credits": 2.0, "cost_usd": 0.02}
    assert result["openrouter"] == {"credits": 0.0, "cost_usd": 0.0}
