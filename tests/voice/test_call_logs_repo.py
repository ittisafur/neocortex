"""Tests for `CallLogsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.call_logs import CallLogsRepo


@pytest.mark.asyncio
async def test_create_and_get_by_room():
    repo = CallLogsRepo(FakeD1())

    created = await repo.create(
        phone_number="+1555",
        outcome="booked",
        reason="demo",
        duration_seconds=42,
        room="room-xyz",
        transcript="hello",
    )

    assert created["phone_number"] == "+1555"
    assert created["duration_seconds"] == 42
    assert created["lead_name"] == ""

    by_room = await repo.get_by_room("room-xyz")
    assert by_room is not None
    assert by_room["id"] == created["id"]


@pytest.mark.asyncio
async def test_set_outcome_and_list():
    repo = CallLogsRepo(FakeD1())
    created = await repo.create(phone_number="+1", outcome="dialing")

    await repo.set_outcome(created["id"], outcome="no_answer", reason="480")
    refreshed = await repo.get(created["id"])
    assert refreshed["outcome"] == "no_answer"
    assert refreshed["reason"] == "480"

    listed = await repo.list()
    assert len(listed) == 1
