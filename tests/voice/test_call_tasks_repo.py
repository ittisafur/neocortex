"""Tests for `CallTasksRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.call_tasks import CallTasksRepo


@pytest.mark.asyncio
async def test_create_inserts_queued_task_with_defaults():
    repo = CallTasksRepo(FakeD1())

    created = await repo.create(
        phone="+15551212",
        company_profile_id="prof_abc",
        lead_name="Ada",
        pain_points=["slow site"],
        business_id="biz_1",
    )

    assert created["status"] == "queued"
    assert created["phone"] == "+15551212"
    assert created["company_profile_id"] == "prof_abc"
    assert created["business_id"] == "biz_1"
    assert created["pain_points"] == ["slow site"]
    assert created["qualification_questions"] == []
    assert created["room"] == ""
    assert created["scout_handoff_id"] == ""


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown():
    repo = CallTasksRepo(FakeD1())
    assert await repo.get("missing") is None


@pytest.mark.asyncio
async def test_update_partial_status_and_room():
    repo = CallTasksRepo(FakeD1())
    created = await repo.create(phone="+1", company_profile_id="p1")

    updated = await repo.update(created["id"], status="dialing", room="room-1")

    assert updated is not None
    assert updated["status"] == "dialing"
    assert updated["room"] == "room-1"
    assert updated["outcome"] == ""


@pytest.mark.asyncio
async def test_find_by_phone_returns_newest_active_only():
    repo = CallTasksRepo(FakeD1())
    first = await repo.create(phone="+1555", company_profile_id="p1")
    second = await repo.create(phone="+1555", company_profile_id="p1")
    await repo.update(first["id"], status="done")

    found = await repo.find_by_phone("+1555")
    assert found is not None
    assert found["id"] == second["id"]


@pytest.mark.asyncio
async def test_list_orders_newest_first():
    repo = CallTasksRepo(FakeD1())
    a = await repo.create(phone="+1", company_profile_id="p1")
    b = await repo.create(phone="+2", company_profile_id="p1")

    listed = await repo.list()
    assert [t["id"] for t in listed][0] == b["id"]
    assert {t["id"] for t in listed} == {a["id"], b["id"]}
