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

    other = await repo.create(phone="+2", company_profile_id="p1")
    updated = await repo.update(created["id"], status="dialing", room="room-1")

    assert updated is not None
    assert updated["status"] == "dialing"
    assert updated["room"] == "room-1"
    assert updated["outcome"] == ""
    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["status"] == "queued"
    assert untouched["phone"] == "+2"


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


@pytest.mark.asyncio
async def test_claim_for_dial_is_exclusive_and_leaves_other_rows():
    repo = CallTasksRepo(FakeD1())
    target = await repo.create(phone="+1555", company_profile_id="p1")
    other = await repo.create(phone="+1666", company_profile_id="p1")

    claimed = await repo.claim_for_dial(target["id"])
    assert claimed is not None
    assert claimed["status"] == "dialing"
    assert await repo.claim_for_dial(target["id"]) is None

    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["status"] == "queued"
    assert untouched["phone"] == "+1666"


@pytest.mark.asyncio
async def test_get_does_not_treat_a_list_as_an_id():
    repo = CallTasksRepo(FakeD1())
    created = await repo.create(phone="+1555", company_profile_id="p1")
    assert await repo.get([created["id"]]) is None  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_claim_for_dial_rejects_done_and_cancelled():
    repo = CallTasksRepo(FakeD1())
    done = await repo.create(phone="+1555", company_profile_id="p1")
    cancelled = await repo.create(phone="+1666", company_profile_id="p1")
    await repo.update(done["id"], status="done")
    await repo.update(cancelled["id"], status="cancelled")
    assert await repo.claim_for_dial(done["id"]) is None
    assert await repo.claim_for_dial(cancelled["id"]) is None
    assert (await repo.get(done["id"]))["status"] == "done"
    assert (await repo.get(cancelled["id"]))["status"] == "cancelled"


@pytest.mark.asyncio
async def test_update_if_editable_refuses_dialing_and_leaves_other_row():
    repo = CallTasksRepo(FakeD1())
    target = await repo.create(phone="+1555", company_profile_id="p1")
    other = await repo.create(phone="+1666", company_profile_id="p1")
    await repo.claim_for_dial(target["id"])
    assert await repo.update_if_editable(target["id"], phone="+1999") is None
    claimed = await repo.get(target["id"])
    assert claimed is not None
    assert claimed["phone"] == "+1555"
    assert claimed["status"] == "dialing"
    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["phone"] == "+1666"
    assert untouched["status"] == "queued"


@pytest.mark.asyncio
async def test_find_by_phone_skips_done_and_returns_newest_active():
    repo = CallTasksRepo(FakeD1())
    older = await repo.create(phone="+1555", company_profile_id="p1")
    newer = await repo.create(phone="+1555", company_profile_id="p1")
    done = await repo.create(phone="+1555", company_profile_id="p1")
    await repo.update(done["id"], status="done")
    found = await repo.find_by_phone("+1555")
    assert found is not None
    assert found["id"] == newer["id"]
    assert found["id"] != older["id"]
