"""Smoke-check that 0005_voice.sql applies cleanly on top of 0001 and
creates the expected tables/columns (including Scout handoff
`business_id` on `call_tasks`).
"""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1


@pytest.mark.asyncio
async def test_voice_tables_exist_with_expected_columns():
    db = FakeD1()
    tables = {
        row["name"]
        for row in await db.all(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    expected = {
        "call_tasks",
        "call_logs",
        "appointments",
        "recordings",
        "inbound_texts",
        "latency_metrics",
        "runtime_settings",
        "prompt_templates",
        "error_logs",
    }
    assert expected.issubset(tables)

    cols = {
        row["name"]
        for row in await db.all("PRAGMA table_info(call_tasks)")
    }
    assert "business_id" in cols
    assert "company_profile_id" in cols
    assert "workspace_id" not in cols

    # No FK from call_tasks into company_profiles (Atlas not required).
    fks = await db.all("PRAGMA foreign_key_list(call_tasks)")
    assert fks == []
