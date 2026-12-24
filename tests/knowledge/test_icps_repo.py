"""Tests for `neocortex.db.repos.icps.IcpsRepo` against a hand-written
`FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js` imports. See
`tests/knowledge/test_profiles_repo.py` for the shared rationale behind this
style.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from sqlite_fakes import IcpRepoDb as FakeD1

from neocortex.db.repos.icps import IcpsRepo


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_with_draft_status_and_version_1():
    db = FakeD1()
    repo = IcpsRepo(db)

    created = await repo.create(
        profile_id="prof_1", title="Homeowners", prompt="target homeowners", icp={"target_industries": ["home services"]}
    )

    assert created["id"].startswith("icp_")
    assert created["version"] == 1
    assert created["status"] == "draft"
    assert created["approved_at"] == ""
    assert created["icp"] == {"target_industries": ["home services"]}
    assert "icp_json" not in created
    # Underlying storage is a real JSON string.
    assert json.loads(db.rows[created["id"]]["icp_json"]) == {"target_industries": ["home services"]}


@pytest.mark.asyncio
async def test_create_increments_version_per_profile():
    db = FakeD1()
    repo = IcpsRepo(db)

    first = await repo.create(profile_id="prof_1", title="v1", prompt="p", icp={})
    second = await repo.create(profile_id="prof_1", title="v2", prompt="p", icp={})
    other_profile = await repo.create(profile_id="prof_2", title="v1-other", prompt="p", icp={})

    assert first["version"] == 1
    assert second["version"] == 2
    # A different profile's icps start their own version sequence.
    assert other_profile["version"] == 1


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_icp():
    db = FakeD1()
    repo = IcpsRepo(db)

    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_list_filters_by_profile_id_newest_version_first():
    db = FakeD1()
    repo = IcpsRepo(db)
    await repo.create(profile_id="prof_1", title="v1", prompt="p", icp={})
    v2 = await repo.create(profile_id="prof_1", title="v2", prompt="p", icp={})
    await repo.create(profile_id="prof_2", title="other", prompt="p", icp={})

    listed = await repo.list("prof_1")

    assert len(listed) == 2
    assert listed[0]["id"] == v2["id"]


@pytest.mark.asyncio
async def test_list_without_profile_id_returns_all_icps():
    db = FakeD1()
    repo = IcpsRepo(db)
    await repo.create(profile_id="prof_1", title="a", prompt="p", icp={})
    await repo.create(profile_id="prof_2", title="b", prompt="p", icp={})

    listed = await repo.list()

    assert len(listed) == 2


@pytest.mark.asyncio
async def test_list_without_profile_id_orders_newest_updated_at_first():
    db = FakeD1()
    repo = IcpsRepo(db)
    older = await repo.create(profile_id="prof_1", title="old", prompt="p", icp={})
    newer = await repo.create(profile_id="prof_2", title="new", prompt="p", icp={})
    db._conn.execute(
        "UPDATE icps SET updated_at = ? WHERE id = ?",
        ("2026-01-01T00:00:00+00:00", older["id"]),
    )
    db._conn.execute(
        "UPDATE icps SET updated_at = ? WHERE id = ?",
        ("2026-01-02T00:00:00+00:00", newer["id"]),
    )

    listed = await repo.list()

    assert [row["id"] for row in listed] == [newer["id"], older["id"]]


@pytest.mark.asyncio
async def test_get_does_not_treat_a_list_or_object_as_an_id():
    db = FakeD1()
    repo = IcpsRepo(db)
    created = await repo.create(profile_id="prof_1", title="t", prompt="p", icp={})

    for probe in ([created["id"]], {"id": created["id"]}):
        try:
            found = await repo.get(probe)
        except Exception:
            found = None
        assert found is None


@pytest.mark.asyncio
async def test_set_status_returns_none_for_unknown_icp():
    db = FakeD1()
    repo = IcpsRepo(db)

    assert await repo.set_status("does-not-exist", "approved") is None


@pytest.mark.asyncio
async def test_set_status_to_approved_sets_approved_at():
    db = FakeD1()
    repo = IcpsRepo(db)
    created = await repo.create(profile_id="prof_1", title="t", prompt="p", icp={})
    assert created["approved_at"] == ""

    updated = await repo.set_status(created["id"], "approved")

    assert updated["status"] == "approved"
    assert updated["approved_at"] != ""


@pytest.mark.asyncio
async def test_set_status_to_archived_does_not_touch_approved_at():
    db = FakeD1()
    repo = IcpsRepo(db)
    created = await repo.create(profile_id="prof_1", title="t", prompt="p", icp={})
    await repo.set_status(created["id"], "approved")

    archived = await repo.set_status(created["id"], "archived")

    assert archived["status"] == "archived"
    assert archived["approved_at"] != ""  # preserved from the approve step


@pytest.mark.asyncio
async def test_set_status_leaves_an_unrelated_icp_untouched():
    db = FakeD1()
    repo = IcpsRepo(db)
    first = await repo.create(profile_id="prof_1", title="a", prompt="p", icp={})
    second = await repo.create(profile_id="prof_1", title="b", prompt="p", icp={})

    await repo.set_status(first["id"], "approved")

    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["status"] == "draft"
    assert leftover["title"] == "b"
