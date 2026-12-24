"""Tests for `neocortex.db.repos.business_research.BusinessResearchRepo`
against the shared `FakeD1` in `tests/scout/conftest.py`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.business_research import BusinessResearchRepo


@pytest.mark.asyncio
async def test_get_by_business_id_returns_none_when_absent():
    repo = BusinessResearchRepo(FakeD1())
    assert await repo.get_by_business_id("does-not-exist") is None


@pytest.mark.asyncio
async def test_upsert_inserts_a_new_row_with_declared_defaults_for_missing_fields():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    repo = BusinessResearchRepo(db)
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    await repo.upsert(biz["id"], research_status="completed", website_title="Acme Co")

    row = await repo.get_by_business_id(biz["id"])
    assert row is not None
    assert row["id"].startswith("res_")
    assert row["research_status"] == "completed"
    assert row["website_title"] == "Acme Co"
    # Everything not passed in falls back to this repo's declared defaults.
    assert row["ssl_enabled"] == 0
    assert row["has_contact_form"] == 0
    assert row["lead_capture_score"] == 0
    assert row["signals_json"] == "{}"
    assert row["evidence_json"] == "[]"


@pytest.mark.asyncio
async def test_upsert_coerces_bool_fields_to_integers():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    repo = BusinessResearchRepo(db)
    biz = await businesses.create(name="Acme")

    await repo.upsert(biz["id"], ssl_enabled=True, has_contact_form=True, has_booking=False)

    row = await repo.get_by_business_id(biz["id"])
    assert row["ssl_enabled"] == 1
    assert row["has_contact_form"] == 1
    assert row["has_booking"] == 0


@pytest.mark.asyncio
async def test_upsert_on_existing_row_is_a_partial_merge_not_a_full_replace():
    """Mirrors the TS catch block's narrow `.set({researchStatus:
    "FAILED", ...})` update: re-upserting with only 2 fields must NOT
    clobber a prior successful snapshot's scores/signals back to defaults.
    """
    db = FakeD1()
    businesses = BusinessesRepo(db)
    repo = BusinessResearchRepo(db)
    biz = await businesses.create(name="Acme")

    await repo.upsert(
        biz["id"],
        research_status="completed",
        lead_capture_score=0.8,
        has_contact_form=True,
        signals_json='{"has_contact_form": true}',
    )

    # A later failure only overwrites research_status/research_summary.
    await repo.upsert(biz["id"], research_status="failed", research_summary="fetch timed out")

    row = await repo.get_by_business_id(biz["id"])
    assert row["research_status"] == "failed"
    assert row["research_summary"] == "fetch timed out"
    # Prior scores/signals survive untouched.
    assert row["lead_capture_score"] == 0.8
    assert row["has_contact_form"] == 1
    assert row["signals_json"] == '{"has_contact_form": true}'


@pytest.mark.asyncio
async def test_upsert_leaves_an_unrelated_research_row_untouched():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    repo = BusinessResearchRepo(db)
    target = await businesses.create(name="Acme")
    other = await businesses.create(name="Other")
    await repo.upsert(target["id"], research_status="completed", website_title="Acme")
    await repo.upsert(other["id"], research_status="completed", website_title="Other")

    await repo.upsert(target["id"], research_status="failed", research_summary="timeout")

    untouched = await repo.get_by_business_id(other["id"])
    assert untouched["research_status"] == "completed"
    assert untouched["website_title"] == "Other"


@pytest.mark.asyncio
async def test_upsert_only_ever_creates_one_row_per_business():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    repo = BusinessResearchRepo(db)
    biz = await businesses.create(name="Acme")

    await repo.upsert(biz["id"], research_status="completed")
    await repo.upsert(biz["id"], research_status="completed", website_title="Second pass")

    rows = await db.all("SELECT * FROM business_research WHERE business_id = ?", biz["id"])
    assert len(rows) == 1
    assert rows[0]["website_title"] == "Second pass"
