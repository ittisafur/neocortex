"""Tests for `RecordingsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.recordings import RecordingsRepo


@pytest.mark.asyncio
async def test_create_and_list_by_room():
    repo = RecordingsRepo(FakeD1())

    await repo.create(room="room-a", kind="mix", r2_key="calls/room-a/mix.ogg")
    await repo.create(
        room="room-a", kind="jake", r2_key="calls/room-a/jake.wav", phone="+1555"
    )
    await repo.create(room="room-b", kind="mix", r2_key="calls/room-b/mix.ogg")

    by_room = await repo.list(room="room-a")
    assert len(by_room) == 2
    assert {r["kind"] for r in by_room} == {"mix", "jake"}

    by_phone = await repo.list(phone="+1555")
    assert len(by_phone) == 1
    assert by_phone[0]["kind"] == "jake"


@pytest.mark.asyncio
async def test_create_leaves_unrelated_row_untouched():
    repo = RecordingsRepo(FakeD1())
    first = await repo.create(room="room-a", kind="mix", r2_key="calls/room-a/mix.ogg")
    second = await repo.create(room="room-b", kind="jake", r2_key="calls/room-b/jake.wav")
    kept = await repo.get(first["id"])
    other = await repo.get(second["id"])
    assert kept is not None
    assert kept["r2_key"] == "calls/room-a/mix.ogg"
    assert other is not None
    assert other["room"] == "room-b"
