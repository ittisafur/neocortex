"""Tests for `ErrorLogsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.error_logs import ErrorLogsRepo


@pytest.mark.asyncio
async def test_create_truncates_and_lists():
    repo = ErrorLogsRepo(FakeD1())

    created = await repo.create(
        source="agent",
        message="x" * 600,
        detail="y" * 2500,
        level="warning",
    )

    assert len(created["message"]) == 500
    assert len(created["detail"]) == 2000
    assert created["level"] == "warning"

    listed = await repo.list()
    assert len(listed) == 1
