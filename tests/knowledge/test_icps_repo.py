"""Tests for `neocortex.db.repos.icps.IcpsRepo` against a hand-written
`FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js` imports. See
`tests/knowledge/test_profiles_repo.py` for the shared rationale behind this
style.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from neocortex.db.repos.icps import IcpsRepo

_ICP_COLUMNS = ("id", "profile_id", "version", "title", "prompt", "icp_json", "created_at", "updated_at")


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, (
                f"FakeD1 received None at position {i} for SQL: {sql!r} — "
                "this would raise D1Error against the real D1 binding "
                "(see neocortex.db.d1 module docstring)."
            )

    async def run(self, sql: str, *params: Any) -> dict:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()

        if normalized.startswith("INSERT INTO ICPS"):
            row = dict(zip(_ICP_COLUMNS, params))
            row["status"] = "draft"
            row["approved_at"] = ""
            self.rows[row["id"]] = row
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE ICPS SET STATUS"):
            status, approved_at, updated_at, icp_id = params
            row = self.rows[icp_id]
            row["status"] = status
            row["approved_at"] = approved_at
            row["updated_at"] = updated_at
            return {"changes": 1, "last_row_id": None}

        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()

        if normalized.startswith("SELECT * FROM ICPS WHERE ID"):
            (icp_id,) = params
            row = self.rows.get(icp_id)
            return dict(row) if row else None

        if normalized.startswith("SELECT MAX(VERSION) AS MAX_V FROM ICPS WHERE PROFILE_ID"):
            (profile_id,) = params
            versions = [r["version"] for r in self.rows.values() if r["profile_id"] == profile_id]
            return {"max_v": max(versions) if versions else None}

        raise NotImplementedError(f"FakeD1.first doesn't know how to handle: {sql!r}")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()

        if normalized.startswith("SELECT * FROM ICPS WHERE PROFILE_ID"):
            (profile_id,) = params
            return sorted(
                (dict(r) for r in self.rows.values() if r["profile_id"] == profile_id),
                key=lambda r: (r["version"], r["updated_at"]),
                reverse=True,
            )

        if normalized.startswith("SELECT * FROM ICPS ORDER BY UPDATED_AT"):
            return sorted(
                (dict(r) for r in self.rows.values()),
                key=lambda r: r["updated_at"],
                reverse=True,
            )

        raise NotImplementedError(f"FakeD1.all doesn't know how to handle: {sql!r}")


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
