"""Tests for `LatencyMetricsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo


@pytest.mark.asyncio
async def test_create_and_get_latency_summary():
    repo = LatencyMetricsRepo(FakeD1())

    await repo.create(type="turn_gap", reply_gap_ms=120.0)
    await repo.create(type="speech", speech_ms=800.0, completion_tokens=10)

    summary = await repo.get_latency()
    assert summary["count"] == 2
    assert summary["summary"]["avg_reply_gap_ms"] == 120.0
    assert summary["summary"]["avg_speech_ms"] == 800.0
    assert len(summary["turns"]) == 2


@pytest.mark.asyncio
async def test_create_leaves_unrelated_row_untouched():
    repo = LatencyMetricsRepo(FakeD1())
    first = await repo.create(type="turn_gap", reply_gap_ms=120.0)
    second = await repo.create(type="speech", speech_ms=800.0)
    rows = await repo.list_recent()
    by_id = {row["id"]: row for row in rows}
    assert by_id[first["id"]]["reply_gap_ms"] == 120.0
    assert by_id[second["id"]]["speech_ms"] == 800.0
    assert by_id[first["id"]]["type"] == "turn_gap"
