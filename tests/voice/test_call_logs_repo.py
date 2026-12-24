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


@pytest.mark.asyncio
async def test_set_outcome_leaves_unrelated_row_untouched():
    repo = CallLogsRepo(FakeD1())
    created = await repo.create(phone_number="+1", outcome="dialing")
    other = await repo.create(phone_number="+2", outcome="dialing")
    await repo.set_outcome(created["id"], outcome="no_answer", reason="480")
    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["outcome"] == "dialing"
    assert untouched["phone_number"] == "+2"


@pytest.mark.asyncio
async def test_complete_by_room_leaves_unrelated_row_untouched():
    repo = CallLogsRepo(FakeD1())
    open_row = await repo.create(phone_number="+1555", outcome="", room="room-a")
    other = await repo.create(phone_number="+1666", outcome="", room="room-b")
    updated = await repo.complete_by_room(
        "room-a",
        phone_number="+1555",
        outcome="booked",
        reason="demo",
    )
    assert updated["id"] == open_row["id"]
    assert updated["outcome"] == "booked"
    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["outcome"] == ""
    assert untouched["room"] == "room-b"


@pytest.mark.asyncio
async def test_list_by_rooms_returns_newest_log():
    repo = CallLogsRepo(FakeD1())
    older = await repo.create(phone_number="+1555", outcome="no_answer", room="room-a")
    newer = await repo.create(phone_number="+1555", outcome="booked", room="room-a")
    found = await repo.list_by_rooms(["room-a"])
    assert found["room-a"]["id"] == newer["id"]
    assert found["room-a"]["id"] != older["id"]
