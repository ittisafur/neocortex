"""Tests for `neocortex.db.repos.profiles.ProfilesRepo` against a
hand-written `FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js`
imports.

Mirrors the `FakeD1` style in `tests/llm/test_budget.py` / `tests/jobs/
test_jobs_repo.py`: a minimal in-memory stand-in implementing just enough of
`all`/`first`/`run` to serve the exact queries `ProfilesRepo` issues against
`company_profiles`/`knowledge_chunks`/`knowledge_documents`/`icps`.
Crucially, this fake also asserts no `None` is ever passed as a bind param —
mirroring the guard `neocortex.db.d1.D1._prepare` enforces for real, so a
regression in `ProfilesRepo` (accidentally defaulting an optional field to
`None` instead of `""`/`[]`) fails loudly here instead of only at
`pywrangler deploy` time.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from neocortex.db.repos.profiles import ProfilesRepo

_PROFILE_COLUMNS = (
    "id",
    "name",
    "description",
    "service_areas",
    "pricing",
    "hours",
    "guarantees",
    "benefits",
    "booking_rules",
    "prohibited_claims",
    "sales_tone",
    "services_json",
    "faqs_json",
    "qualification_questions_json",
    "objection_responses_json",
    "escalation_phone",
    "escalation_email",
    "website_url",
    "kind",
    "created_at",
    "updated_at",
)

_UPDATE_SET_COLUMNS = (
    "name",
    "description",
    "service_areas",
    "pricing",
    "hours",
    "guarantees",
    "benefits",
    "booking_rules",
    "prohibited_claims",
    "sales_tone",
    "services_json",
    "faqs_json",
    "qualification_questions_json",
    "objection_responses_json",
    "escalation_phone",
    "escalation_email",
    "website_url",
    "kind",
    "updated_at",
)


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.chunks: list[dict] = []
        self.documents: list[dict] = []
        self.icps: list[dict] = []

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

        if normalized.startswith("INSERT INTO COMPANY_PROFILES"):
            row = dict(zip(_PROFILE_COLUMNS, params))
            self.rows[row["id"]] = row
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE COMPANY_PROFILES SET"):
            *set_values, profile_id = params
            row = self.rows[profile_id]
            row.update(dict(zip(_UPDATE_SET_COLUMNS, set_values)))
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("DELETE FROM COMPANY_PROFILES"):
            (profile_id,) = params
            self.rows.pop(profile_id, None)
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("DELETE FROM KNOWLEDGE_CHUNKS"):
            (profile_id,) = params
            self.chunks = [c for c in self.chunks if c["profile_id"] != profile_id]
            return {"changes": 0, "last_row_id": None}

        if normalized.startswith("DELETE FROM KNOWLEDGE_DOCUMENTS"):
            (profile_id,) = params
            self.documents = [d for d in self.documents if d["profile_id"] != profile_id]
            return {"changes": 0, "last_row_id": None}

        if normalized.startswith("DELETE FROM ICPS"):
            (profile_id,) = params
            self.icps = [i for i in self.icps if i["profile_id"] != profile_id]
            return {"changes": 0, "last_row_id": None}

        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT * FROM COMPANY_PROFILES WHERE ID"):
            (profile_id,) = params
            row = self.rows.get(profile_id)
            return dict(row) if row else None
        raise NotImplementedError(f"FakeD1.first doesn't know how to handle: {sql!r}")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT * FROM COMPANY_PROFILES ORDER BY UPDATED_AT"):
            return sorted(
                (dict(r) for r in self.rows.values()),
                key=lambda r: r["updated_at"],
                reverse=True,
            )
        raise NotImplementedError(f"FakeD1.all doesn't know how to handle: {sql!r}")


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_and_returns_it():
    db = FakeD1()
    repo = ProfilesRepo(db)

    created = await repo.create(name="Acme Plumbing")

    assert created["id"].startswith("prof_")
    assert created["name"] == "Acme Plumbing"
    # Every optional string field defaults to "" (never None).
    assert created["description"] == ""
    assert created["escalation_phone"] == ""
    # JSON-ish fields default to parsed empty lists, keyed without `_json`.
    assert created["services"] == []
    assert created["faqs"] == []
    assert created["qualification_questions"] == []
    assert created["objection_responses"] == []
    assert "services_json" not in created
    assert "faqs_json" not in created


@pytest.mark.asyncio
async def test_create_stores_json_fields_as_real_json_and_parses_them_back():
    db = FakeD1()
    repo = ProfilesRepo(db)

    created = await repo.create(
        name="Acme",
        services=[{"name": "Drain cleaning"}],
        faqs=[{"q": "Open Sundays?", "a": "No"}],
        qualification_questions=["Budget?"],
        objection_responses=[{"objection": "Too pricey", "response": "Financing available"}],
    )

    assert created["services"] == [{"name": "Drain cleaning"}]
    assert created["faqs"] == [{"q": "Open Sundays?", "a": "No"}]
    assert created["qualification_questions"] == ["Budget?"]
    assert created["objection_responses"] == [
        {"objection": "Too pricey", "response": "Financing available"}
    ]
    # Underlying storage really is a JSON string, not a Python object.
    raw = db.rows[created["id"]]
    assert isinstance(raw["services_json"], str)
    assert json.loads(raw["services_json"]) == [{"name": "Drain cleaning"}]


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_profile():
    db = FakeD1()
    repo = ProfilesRepo(db)

    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_list_orders_newest_updated_at_first():
    db = FakeD1()
    repo = ProfilesRepo(db)

    first = await repo.create(name="First")
    second = await repo.create(name="Second")
    # Force a distinct, later `updated_at` on `first` via an update.
    await repo.update(first["id"], name="First (renamed)")

    listed = await repo.list()

    assert [p["id"] for p in listed][0] == first["id"]
    assert {p["id"] for p in listed} == {first["id"], second["id"]}


@pytest.mark.asyncio
async def test_update_partial_patch_keeps_existing_values_for_missing_fields():
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(
        name="Acme",
        description="Original description",
        services=[{"name": "Drain cleaning"}],
    )

    updated = await repo.update(created["id"], name="Acme Renamed")

    assert updated is not None
    assert updated["name"] == "Acme Renamed"
    # Untouched fields survive the partial update unchanged.
    assert updated["description"] == "Original description"
    assert updated["services"] == [{"name": "Drain cleaning"}]


@pytest.mark.asyncio
async def test_update_overwrites_json_fields_when_given():
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(name="Acme", services=[{"name": "Old service"}])

    updated = await repo.update(created["id"], services=[{"name": "New service"}])

    assert updated["services"] == [{"name": "New service"}]


@pytest.mark.asyncio
async def test_update_returns_none_for_unknown_profile():
    db = FakeD1()
    repo = ProfilesRepo(db)

    assert await repo.update("does-not-exist", name="whatever") is None


@pytest.mark.asyncio
async def test_delete_returns_false_for_unknown_profile():
    db = FakeD1()
    repo = ProfilesRepo(db)

    assert await repo.delete("does-not-exist") is False


@pytest.mark.asyncio
async def test_delete_removes_profile_and_cascades_to_dependents():
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(name="Acme")
    db.chunks.append({"profile_id": created["id"]})
    db.documents.append({"profile_id": created["id"]})
    db.icps.append({"profile_id": created["id"]})

    deleted = await repo.delete(created["id"])

    assert deleted is True
    assert await repo.get(created["id"]) is None
    assert db.chunks == []
    assert db.documents == []
    assert db.icps == []


@pytest.mark.asyncio
async def test_full_round_trip_create_get_update_delete():
    db = FakeD1()
    repo = ProfilesRepo(db)

    created = await repo.create(name="Acme", website_url="https://acme.example")
    fetched = await repo.get(created["id"])
    assert fetched == created

    updated = await repo.update(created["id"], website_url="https://acme.example/v2")
    assert updated["website_url"] == "https://acme.example/v2"

    assert await repo.delete(created["id"]) is True
    assert await repo.get(created["id"]) is None


@pytest.mark.asyncio
async def test_kind_defaults_to_freelancer_and_round_trips_agency():
    db = FakeD1()
    repo = ProfilesRepo(db)

    solo = await repo.create(name="Jane")
    team = await repo.create(name="Northwind", kind="agency")

    assert solo["kind"] == "freelancer"
    assert team["kind"] == "agency"
    assert db.rows[team["id"]]["kind"] == "agency"

    updated = await repo.update(solo["id"], kind="agency")
    assert updated["kind"] == "agency"
    kept = await repo.update(solo["id"], name="Jane Doe")
    assert kept["kind"] == "agency"


@pytest.mark.asyncio
async def test_row_without_kind_reads_as_freelancer():
    """Rows written before `0013_profile_kind.sql` (or a fake without the
    column) still read as the default kind."""
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(name="Legacy Co")
    db.rows[created["id"]].pop("kind")

    assert (await repo.get(created["id"]))["kind"] == "freelancer"
