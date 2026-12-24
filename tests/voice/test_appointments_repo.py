"""Tests for `AppointmentsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo


@pytest.mark.asyncio
async def test_create_check_slot_and_list():
    repo = AppointmentsRepo(FakeD1())

    assert await repo.check_slot("2026-10-20", "10:00") is True

    created = await repo.create(
        name="Ada",
        phone="+1555",
        date="2026-10-20",
        time="10:00",
        service="demo",
        tz="America/Chicago",
    )

    assert created["status"] == "booked"
    assert len(created["id"][:8].upper()) == 8
    assert await repo.check_slot("2026-10-20", "10:00") is False
    assert await repo.check_slot("2026-10-20", "11:00") is True

    listed = await repo.list()
    assert len(listed) == 1
    assert listed[0]["name"] == "Ada"


@pytest.mark.asyncio
async def test_create_leaves_unrelated_row_untouched():
    repo = AppointmentsRepo(FakeD1())
    first = await repo.create(
        name="Ada", phone="+1555", date="2026-10-20", time="10:00", service="demo"
    )
    second = await repo.create(
        name="Bea", phone="+1666", date="2026-10-20", time="11:00", service="demo"
    )
    kept = await repo.get(first["id"])
    other = await repo.get(second["id"])
    assert kept is not None
    assert kept["name"] == "Ada"
    assert other is not None
    assert other["name"] == "Bea"
    assert other["time"] == "11:00"


@pytest.mark.asyncio
async def test_list_with_call_joins_booked_call():
    db = FakeD1()
    appts = AppointmentsRepo(db)
    calls = CallLogsRepo(db)

    await appts.create(
        name="Ada", phone="+1555", date="2026-10-20", time="10:00", service="demo"
    )
    call = await calls.create(phone_number="+1555", outcome="booked", room="r1")

    rows = await appts.list_with_call()
    assert len(rows) == 1
    assert rows[0]["call_id"] == call["id"]
