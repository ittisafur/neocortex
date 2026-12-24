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

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from sqlite_fakes import ProfileRepoDb as FakeD1

from neocortex.db.repos.profiles import ProfilesRepo, _map_row, bind_database
from neocortex.db.session import Database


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
    other = await repo.create(name="Other")
    db.chunks.append({"id": "chk_gone", "profile_id": created["id"]})
    db.documents.append({"id": "doc_gone", "profile_id": created["id"]})
    db.icps.append({"id": "icp_gone", "profile_id": created["id"]})
    db.chunks.append({"id": "chk_keep", "profile_id": other["id"]})
    db.documents.append({"id": "doc_keep", "profile_id": other["id"]})
    db.icps.append({"id": "icp_keep", "profile_id": other["id"]})
    # Manual cascade must still run when SQLite/D1 FK enforcement is off.
    db.disable_foreign_keys()

    deleted = await repo.delete(created["id"])

    assert deleted is True
    assert await repo.get(created["id"]) is None
    remaining_chunks = {
        row[0] for row in db._conn.execute("SELECT id FROM knowledge_chunks")
    }
    remaining_docs = {
        row[0] for row in db._conn.execute("SELECT id FROM knowledge_documents")
    }
    remaining_icps = {row[0] for row in db._conn.execute("SELECT id FROM icps")}
    assert remaining_chunks == {"chk_keep"}
    assert remaining_docs == {"doc_keep"}
    assert remaining_icps == {"icp_keep"}
    leftover = await repo.get(other["id"])
    assert leftover is not None
    assert leftover["name"] == "Other"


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
async def test_update_leaves_an_unrelated_profile_untouched():
    db = FakeD1()
    repo = ProfilesRepo(db)
    first = await repo.create(name="One")
    second = await repo.create(name="Two")

    await repo.update(first["id"], name="One renamed")

    untouched = await repo.get(second["id"])
    assert untouched is not None
    assert untouched["name"] == "Two"


@pytest.mark.asyncio
async def test_delete_leaves_an_unrelated_profile_untouched():
    db = FakeD1()
    repo = ProfilesRepo(db)
    first = await repo.create(name="One")
    second = await repo.create(name="Two")
    db.chunks.append({"id": "chk_two", "profile_id": second["id"]})
    db.documents.append({"id": "doc_two", "profile_id": second["id"]})
    db.icps.append({"id": "icp_two", "profile_id": second["id"]})

    assert await repo.delete(first["id"]) is True
    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["name"] == "Two"
    assert db._conn.execute(
        "SELECT id FROM knowledge_chunks WHERE id = 'chk_two'"
    ).fetchone()
    assert db._conn.execute(
        "SELECT id FROM knowledge_documents WHERE id = 'doc_two'"
    ).fetchone()
    assert db._conn.execute("SELECT id FROM icps WHERE id = 'icp_two'").fetchone()


@pytest.mark.asyncio
async def test_get_does_not_treat_a_list_or_object_as_an_id():
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(name="Acme")

    for probe in ([created["id"]], {"id": created["id"]}):
        try:
            found = await repo.get(probe)
        except Exception:
            found = None
        assert found is None


@pytest.mark.asyncio
async def test_row_without_kind_reads_as_freelancer():
    """Rows written before `0013_profile_kind.sql` (or a fake without the
    column) still read as the default kind."""
    db = FakeD1()
    repo = ProfilesRepo(db)
    created = await repo.create(name="Legacy Co")
    row = dict(db.rows[created["id"]])
    row.pop("kind")

    assert _map_row(row)["kind"] == "freelancer"


def test_knowledge_sqlite_engine_keeps_foreign_keys_on():
    db = FakeD1()
    enabled = db._conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert enabled == 1


def test_bind_database_does_not_hijack_a_d1_binding_with_prepare():
    support_path = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
    spec = importlib.util.spec_from_file_location(
        "neocortex_test_db_support_bind_database", support_path
    )
    support = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(support)

    binding = support.make_d1_binding()
    database = bind_database(binding)

    assert isinstance(database, Database)
    assert database._engine.dialect.name == "cloudflare_d1"
    assert getattr(binding, "sqlalchemy_engine", None) is None


@pytest.mark.asyncio
async def test_bind_database_still_accepts_a_conn_only_fake():
    class ConnOnly:
        def __init__(self) -> None:
            self._conn = FakeD1()._conn

    repo = ProfilesRepo(ConnOnly())
    created = await repo.create(name="Shim Co")
    assert created["name"] == "Shim Co"
