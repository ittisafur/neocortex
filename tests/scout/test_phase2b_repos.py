"""Repo tests for Phase 2b Scout AI tables (0004_scout_ai.sql)."""

from __future__ import annotations

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo


async def _biz(db: FakeD1) -> str:
    row = await BusinessesRepo(db).create(name="Acme", website_url="https://acme.example")
    return row["id"]


@pytest.mark.asyncio
async def test_pain_points_replace_cycle():
    db = FakeD1()
    biz_id = await _biz(db)
    repo = PainPointsRepo(db)

    await repo.insert_many(
        biz_id,
        [{"category": "web", "title": "No form", "description": "x", "confidence": 0.8}],
    )
    assert len(await repo.list_for_business(biz_id)) == 1

    await repo.delete_for_business(biz_id)
    await repo.insert_many(
        biz_id,
        [
            {"category": "web", "title": "A", "confidence": 0.5},
            {"category": "seo", "title": "B", "confidence": 0.6},
        ],
    )
    rows = await repo.list_for_business(biz_id)
    assert len(rows) == 2
    assert all(r["id"].startswith("pain_") for r in rows)


@pytest.mark.asyncio
async def test_pain_points_delete_leaves_an_unrelated_business_untouched():
    db = FakeD1()
    target = await _biz(db)
    other = await BusinessesRepo(db).create(name="Other", website_url="https://other.example")
    repo = PainPointsRepo(db)
    await repo.insert_many(target, [{"title": "A", "confidence": 0.5}])
    await repo.insert_many(other["id"], [{"title": "Keep", "confidence": 0.4}])

    await repo.delete_for_business(target)

    kept = await repo.list_for_business(other["id"])
    assert len(kept) == 1
    assert kept[0]["title"] == "Keep"


@pytest.mark.asyncio
async def test_opportunities_uppercases_service_category():
    db = FakeD1()
    biz_id = await _biz(db)
    repo = OpportunitiesRepo(db)
    await repo.insert_many(
        biz_id, [{"service_category": "booking", "title": "Add booking", "confidence": 0.7}]
    )
    rows = await repo.list_for_business(biz_id)
    assert rows[0]["service_category"] == "BOOKING"
    assert rows[0]["id"].startswith("opp_")


@pytest.mark.asyncio
async def test_opportunities_delete_leaves_an_unrelated_business_untouched():
    db = FakeD1()
    target = await _biz(db)
    other = await BusinessesRepo(db).create(name="Other", website_url="https://other.example")
    repo = OpportunitiesRepo(db)
    await repo.insert_many(target, [{"title": "A", "confidence": 0.5}])
    await repo.insert_many(other["id"], [{"title": "Keep", "confidence": 0.4}])

    await repo.delete_for_business(target)

    kept = await repo.list_for_business(other["id"])
    assert len(kept) == 1
    assert kept[0]["title"] == "Keep"


@pytest.mark.asyncio
async def test_lead_scores_upsert():
    db = FakeD1()
    biz_id = await _biz(db)
    repo = LeadScoresRepo(db)

    first = await repo.upsert(
        biz_id,
        overall_score=55,
        fit_score=50,
        need_score=40,
        timing_score=50,
        contactability_score=60,
        service_fit_score=45,
        confidence_score=40,
        explanation=[{"label": "x", "delta": 1}],
        model_version="m1",
    )
    assert first["id"].startswith("score_")
    assert first["explanation"] == [{"label": "x", "delta": 1}]

    second = await repo.upsert(
        biz_id,
        overall_score=70,
        fit_score=60,
        need_score=50,
        timing_score=50,
        contactability_score=60,
        service_fit_score=55,
        confidence_score=50,
        explanation=[],
        model_version="m2",
    )
    assert second["id"] == first["id"]
    assert second["overall_score"] == 70


@pytest.mark.asyncio
async def test_lead_scores_upsert_and_delete_leave_an_unrelated_row_untouched():
    db = FakeD1()
    target = await _biz(db)
    other = await BusinessesRepo(db).create(name="Other", website_url="https://other.example")
    repo = LeadScoresRepo(db)
    kwargs = dict(
        overall_score=55,
        fit_score=50,
        need_score=40,
        timing_score=50,
        contactability_score=60,
        service_fit_score=45,
        confidence_score=40,
        explanation=[],
        model_version="m1",
    )
    await repo.upsert(target, **kwargs)
    await repo.upsert(other["id"], **{**kwargs, "overall_score": 12, "model_version": "keep"})

    await repo.upsert(target, **{**kwargs, "overall_score": 80})
    await repo.delete_for_business(target)

    kept = await repo.get_by_business_id(other["id"])
    assert kept["overall_score"] == 12
    assert kept["model_version"] == "keep"


@pytest.mark.asyncio
async def test_business_enrichment_and_contacts():
    db = FakeD1()
    biz_id = await _biz(db)
    enr = BusinessEnrichmentRepo(db)
    contacts = ContactsRepo(db)

    row = await enr.upsert(biz_id, enrich_status="running")
    assert row["id"].startswith("enr_")
    assert row["enrich_status"] == "running"

    await enr.upsert(
        biz_id,
        enrich_status="completed",
        contacts_found=1,
        summary="1 contact",
        enriched_at="2026-01-01T00:00:00+00:00",
    )
    refreshed = await enr.get_by_business_id(biz_id)
    assert refreshed["contacts_found"] == 1

    other = await BusinessesRepo(db).create(name="Other", website_url="https://other.example")
    await enr.upsert(other["id"], enrich_status="completed", summary="keep me")
    await enr.upsert(biz_id, enrich_status="failed", summary="changed")
    untouched = await enr.get_by_business_id(other["id"])
    assert untouched["summary"] == "keep me"
    assert untouched["enrich_status"] == "completed"

    ct = await contacts.insert(
        biz_id,
        full_name="Ada",
        email="ada@example.com",
        source_provider="fake",
        is_primary=True,
    )
    assert ct["id"].startswith("ct_")
    listed = await contacts.list_for_business(biz_id)
    assert len(listed) == 1
    assert listed[0]["is_primary"] == 1


@pytest.mark.asyncio
async def test_old_apollo_and_snov_contact_sources_still_list():
    # Contacts saved by the dropped finders must still load for display.
    db = FakeD1()
    biz_id = await _biz(db)
    contacts = ContactsRepo(db)

    await contacts.insert(
        biz_id, full_name="Ada", email="ada@example.com", source_provider="apollo"
    )
    await contacts.insert(
        biz_id, full_name="Bea", email="bea@example.com", source_provider="snov"
    )

    listed = await contacts.list_for_business(biz_id)
    assert {c["source_provider"] for c in listed} == {"apollo", "snov"}


@pytest.mark.asyncio
async def test_lead_dossiers_upsert_maps_json():
    db = FakeD1()
    biz_id = await _biz(db)
    repo = LeadDossiersRepo(db)

    dos = await repo.upsert(
        biz_id,
        status="ready",
        angle="visibility",
        call_opener="Hi",
        email_snippet="Hello",
        talk_track=["a", "b"],
        gbp_gaps=["gap"],
        pain_summary=["p1"],
        opportunity_summary=["o1"],
        contact={"email": "a@x.com"},
        icp_id="icp_1",
        icp_snapshot={"messaging_angles": ["x"]},
        raw_json='{"angle":"visibility"}',
    )
    assert dos["id"].startswith("dos_")
    assert dos["talk_track"] == ["a", "b"]
    assert dos["contact"]["email"] == "a@x.com"
    assert dos["icp_id"] == "icp_1"
    assert dos["icp_snapshot"]["messaging_angles"] == ["x"]

    other = await BusinessesRepo(db).create(name="Other", website_url="https://other.example")
    kept = await repo.upsert(other["id"], status="ready", angle="keep")
    await repo.set_status(biz_id, "stale")
    await repo.upsert(biz_id, status="draft", angle="changed")
    untouched = await repo.get_by_business_id(other["id"])
    assert untouched["id"] == kept["id"]
    assert untouched["status"] == "ready"
    assert untouched["angle"] == "keep"
