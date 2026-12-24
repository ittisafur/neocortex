"""Tests for `neocortex.db.repos.businesses.BusinessesRepo` against the
shared `FakeD1` in `tests/scout/conftest.py`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_with_defaults():
    repo = BusinessesRepo(FakeD1())

    created = await repo.create(name="Acme Plumbing", industry="plumbing")

    assert created["id"].startswith("biz_")
    assert created["domain"] == ""
    assert created["website_url"] == ""
    assert created["gbp_claim_status"] == ""
    assert created["gbp_claim_checked_at"] == ""
    assert created["source"] == "manual"
    assert created["lifecycle_status"] == "discovered"
    assert created["latitude"] == 0
    assert created["rating"] == 0


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_business():
    repo = BusinessesRepo(FakeD1())
    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_update_gbp_claim_sets_status_and_checked_at():
    repo = BusinessesRepo(FakeD1())
    created = await repo.create(name="Acme")
    other = await repo.create(name="Other")

    await repo.update_gbp_claim(
        created["id"],
        claim_status="claimed",
        snippet="verified_business",
        rating=4.8,
        review_count=12,
        photo_count=3,
    )


    refreshed = await repo.get(created["id"])
    assert refreshed["gbp_claim_status"] == "claimed"
    assert refreshed["gbp_claim_raw_snippet"] == "verified_business"
    assert refreshed["gbp_claim_checked_at"] != ""
    assert refreshed["rating"] == 4.8
    assert refreshed["review_count"] == 12
    assert refreshed["photo_count"] == 3
    untouched = await repo.get(other["id"])
    assert untouched["gbp_claim_status"] == ""
    assert untouched["name"] == "Other"


@pytest.mark.asyncio
async def test_update_gbp_claim_leaves_an_unrelated_business_untouched():
    repo = BusinessesRepo(FakeD1())
    created = await repo.create(name="Acme")
    other = await repo.create(name="Other")
    await repo.update_gbp_claim(
        other["id"],
        claim_status="claimed",
        snippet="keep",
        rating=3.2,
        review_count=4,
        photo_count=1,
    )

    await repo.update_gbp_claim(
        created["id"],
        claim_status="unclaimed",
        snippet="changed",
        rating=4.8,
        review_count=12,
        photo_count=3,
    )

    untouched = await repo.get(other["id"])
    assert untouched["name"] == "Other"
    assert untouched["gbp_claim_status"] == "claimed"
    assert untouched["gbp_claim_raw_snippet"] == "keep"
    assert untouched["rating"] == 3.2
    assert untouched["review_count"] == 4
    assert untouched["photo_count"] == 1


@pytest.mark.asyncio
async def test_update_gbp_claim_leaves_an_unrelated_business_untouched():
    repo = BusinessesRepo(FakeD1())
    target = await repo.create(name="Acme")
    other = await repo.create(name="Other Co", rating=3.1)

    await repo.update_gbp_claim(
        target["id"],
        claim_status="claimed",
        snippet="verified_business",
        rating=4.8,
        review_count=12,
        photo_count=3,
    )

    untouched = await repo.get(other["id"])
    assert untouched["name"] == "Other Co"
    assert untouched["gbp_claim_status"] == ""
    assert untouched["rating"] == 3.1


@pytest.mark.asyncio
async def test_set_lifecycle_status_persists():
    repo = BusinessesRepo(FakeD1())
    created = await repo.create(name="Acme")
    other = await repo.create(name="Other")

    await repo.set_lifecycle_status(created["id"], "researching")


    refreshed = await repo.get(created["id"])
    assert refreshed["lifecycle_status"] == "researching"
    untouched = await repo.get(other["id"])
    assert untouched["lifecycle_status"] == "discovered"
    assert untouched["name"] == "Other"


@pytest.mark.asyncio
async def test_set_lifecycle_status_leaves_an_unrelated_business_untouched():
    repo = BusinessesRepo(FakeD1())
    created = await repo.create(name="Acme")
    other = await repo.create(name="Other")
    await repo.set_lifecycle_status(other["id"], "qualified")

    await repo.set_lifecycle_status(created["id"], "researching")

    untouched = await repo.get(other["id"])
    assert untouched["name"] == "Other"
    assert untouched["lifecycle_status"] == "qualified"


@pytest.mark.asyncio
async def test_set_lifecycle_status_leaves_an_unrelated_business_untouched():
    repo = BusinessesRepo(FakeD1())
    target = await repo.create(name="Acme")
    other = await repo.create(name="Other Co")

    await repo.set_lifecycle_status(target["id"], "researching")

    assert (await repo.get(other["id"]))["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_list_existing_for_dedupe_returns_minimal_shape():
    repo = BusinessesRepo(FakeD1())
    await repo.create(name="Acme", domain="acme.example.com", phone="555-1234", google_place_id="p1")

    rows = await repo.list_existing_for_dedupe()

    assert len(rows) == 1
    row = rows[0]
    assert set(row.keys()) == {"id", "google_place_id", "domain", "phone", "name", "address"}
    assert row["domain"] == "acme.example.com"
    assert row["google_place_id"] == "p1"


@pytest.mark.asyncio
async def test_list_filters_by_industry_country_state_and_q():
    db = FakeD1()
    repo = BusinessesRepo(db)
    await repo.create(name="Acme Plumbing", industry="plumbing", country="US", state="TX", city="Austin")
    await repo.create(name="Beta Roofing", industry="roofing", country="US", state="CA", city="LA")
    await repo.create(name="Acme Roofing", industry="roofing", country="CA", state="ON", city="Toronto")

    by_industry = await repo.list(industry="roofing")
    assert by_industry["total"] == 2

    by_country = await repo.list(country="US")
    assert by_country["total"] == 2

    by_state = await repo.list(state="TX")
    assert by_state["total"] == 1

    by_q = await repo.list(q="Acme")
    assert by_q["total"] == 2

    everything = await repo.list()
    assert everything["total"] == 3


@pytest.mark.asyncio
async def test_list_filters_by_campaign_id_via_exists_subquery():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    campaigns = CampaignsRepo(db)
    leads = CampaignLeadsRepo(db)

    campaign = await campaigns.create(name="C", industry="x", geography={"country": "US"}, filters={})
    biz_a = await businesses.create(name="A")
    await businesses.create(name="B")  # not attached to the campaign

    await leads.attach(campaign_id=campaign["id"], business_id=biz_a["id"])

    result = await businesses.list(campaign_id=campaign["id"])
    assert result["total"] == 1
    assert result["items"][0]["id"] == biz_a["id"]


@pytest.mark.asyncio
async def test_list_respects_limit_and_offset():
    db = FakeD1()
    repo = BusinessesRepo(db)
    for i in range(5):
        await repo.create(name=f"Biz {i}")

    page1 = await repo.list(limit=2, offset=0)
    page2 = await repo.list(limit=2, offset=2)

    assert page1["total"] == 5
    assert len(page1["items"]) == 2
    assert len(page2["items"]) == 2
    assert {b["id"] for b in page1["items"]}.isdisjoint({b["id"] for b in page2["items"]})


@pytest.mark.asyncio
async def test_full_round_trip_create_get_update_gbp_claim_set_lifecycle():
    repo = BusinessesRepo(FakeD1())

    created = await repo.create(name="Acme", website_url="https://acme.example.com")
    other = await repo.create(name="Other", website_url="https://other.example.com")
    fetched = await repo.get(created["id"])
    assert fetched == created

    await repo.update_gbp_claim(created["id"], claim_status="unknown", snippet="mock_skip")
    await repo.set_lifecycle_status(created["id"], "discovered")

    refreshed = await repo.get(created["id"])
    assert refreshed["gbp_claim_status"] == "unknown"
    assert refreshed["lifecycle_status"] == "discovered"
    untouched = await repo.get(other["id"])
    assert untouched["gbp_claim_status"] == ""
    assert untouched["lifecycle_status"] == "discovered"
    assert untouched["name"] == "Other"
