"""Tests for `neocortex.db.repos.campaign_leads.CampaignLeadsRepo` against
the shared `FakeD1` in `tests/scout/conftest.py`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo


async def _seed_campaign_and_business(db):
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    campaign = await campaigns.create(name="C", industry="x", geography={"country": "US"}, filters={})
    business = await businesses.create(name="B")
    return campaign, business


@pytest.mark.asyncio
async def test_attach_inserts_a_new_lead():
    db = FakeD1()
    campaign, business = await _seed_campaign_and_business(db)
    leads = CampaignLeadsRepo(db)

    await leads.attach(campaign_id=campaign["id"], business_id=business["id"])

    rows = await leads.list_for_campaign(campaign["id"])
    assert len(rows) == 1
    assert rows[0]["business_id"] == business["id"]
    assert rows[0]["status"] == "discovered"


@pytest.mark.asyncio
async def test_attach_accepts_a_custom_status():
    db = FakeD1()
    campaign, business = await _seed_campaign_and_business(db)
    leads = CampaignLeadsRepo(db)

    await leads.attach(campaign_id=campaign["id"], business_id=business["id"], status="qualified")

    rows = await leads.list_for_campaign(campaign["id"])
    assert rows[0]["status"] == "qualified"


@pytest.mark.asyncio
async def test_attach_is_a_no_op_when_already_linked():
    db = FakeD1()
    campaign, business = await _seed_campaign_and_business(db)
    leads = CampaignLeadsRepo(db)

    await leads.attach(campaign_id=campaign["id"], business_id=business["id"])
    await leads.attach(campaign_id=campaign["id"], business_id=business["id"], status="qualified")

    rows = await leads.list_for_campaign(campaign["id"])
    assert len(rows) == 1
    # The second attach() call didn't touch the existing row's status.
    assert rows[0]["status"] == "discovered"


@pytest.mark.asyncio
async def test_list_for_campaign_returns_empty_for_unknown_campaign():
    leads = CampaignLeadsRepo(FakeD1())
    assert await leads.list_for_campaign("does-not-exist") == []


@pytest.mark.asyncio
async def test_list_for_campaign_only_returns_rows_for_that_campaign():
    db = FakeD1()
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)

    campaign_a = await campaigns.create(name="A", industry="x", geography={"country": "US"}, filters={})
    campaign_b = await campaigns.create(name="B", industry="x", geography={"country": "US"}, filters={})
    biz = await businesses.create(name="Biz")

    await leads.attach(campaign_id=campaign_a["id"], business_id=biz["id"])

    assert len(await leads.list_for_campaign(campaign_a["id"])) == 1
    assert len(await leads.list_for_campaign(campaign_b["id"])) == 0


@pytest.mark.asyncio
async def test_list_unscored_with_website_skips_businesses_without_a_website():
    db = FakeD1()
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)
    campaign = await campaigns.create(
        name="C", industry="x", geography={"country": "US"}, filters={}
    )
    with_site = await businesses.create(
        name="Has site", website_url="https://has.example"
    )
    no_site = await businesses.create(name="No site", website_url="")
    await leads.attach(campaign_id=campaign["id"], business_id=with_site["id"])
    await leads.attach(campaign_id=campaign["id"], business_id=no_site["id"])

    found = await leads.list_unscored_with_website(campaign["id"])
    assert found == [with_site["id"]]
