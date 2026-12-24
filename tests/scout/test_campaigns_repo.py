"""Tests for `neocortex.db.repos.campaigns.CampaignsRepo` against the
shared `FakeD1` (real sqlite3 + real migration SQL) in `tests/scout/
conftest.py`."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.campaigns import CampaignsRepo


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_and_returns_it():
    repo = CampaignsRepo(FakeD1())

    created = await repo.create(
        name="Plumbers in Texas",
        industry="plumbing",
        geography={"country": "US", "states": ["TX"], "cities": []},
        filters={"target_decision_makers": [], "target_services": [], "max_results": 40},
        created_by_user_id="user_abc",
    )

    assert created["id"].startswith("camp_")
    assert created["status"] == "draft"
    assert created["description"] == ""
    assert created["geography"] == {"country": "US", "states": ["TX"], "cities": []}
    assert created["filters"]["max_results"] == 40
    assert created["atlas_icp_json"] == {}
    assert created["autopilot_enabled"] is False
    assert created["autopilot_target_leads"] == 40
    assert created["autopilot_min_score"] == 0.55
    assert created["created_by_user_id"] == "user_abc"


@pytest.mark.asyncio
async def test_count_created_since_filters_by_owner_and_time():
    repo = CampaignsRepo(FakeD1())
    await repo.create(
        name="A",
        industry="x",
        geography={"country": "US"},
        filters={},
        created_by_user_id="u1",
    )
    await repo.create(
        name="B",
        industry="x",
        geography={"country": "US"},
        filters={},
        created_by_user_id="u2",
    )
    n = await repo.count_created_since("u1", "1970-01-01T00:00:00+00:00")
    assert n == 1
    assert await repo.count_created_since("u1", "2999-01-01T00:00:00+00:00") == 0


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_campaign():
    repo = CampaignsRepo(FakeD1())
    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_list_orders_newest_created_at_first():
    repo = CampaignsRepo(FakeD1())
    import time

    first = await repo.create(name="First", industry="x", geography={"country": "US"}, filters={})
    time.sleep(0.01)
    second = await repo.create(name="Second", industry="x", geography={"country": "US"}, filters={})

    listed = await repo.list()
    assert [c["id"] for c in listed][0] == second["id"]
    assert {c["id"] for c in listed} == {first["id"], second["id"]}


@pytest.mark.asyncio
async def test_update_status_persists():
    repo = CampaignsRepo(FakeD1())
    created = await repo.create(name="X", industry="x", geography={"country": "US"}, filters={})

    other = await repo.create(name="Y", industry="x", geography={"country": "US"}, filters={})

    await repo.update_status(created["id"], "active")

    refreshed = await repo.get(created["id"])
    assert refreshed["status"] == "active"
    untouched = await repo.get(other["id"])
    assert untouched["status"] == "draft"
    assert untouched["name"] == "Y"


@pytest.mark.asyncio
async def test_get_stats_counts_real_joins_across_tables():
    db = FakeD1()
    repo = CampaignsRepo(db)
    campaign = await repo.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    now = datetime.now(timezone.utc).isoformat()

    # Two businesses attached to the campaign: one with a website, one without.
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, created_at, updated_at) "
        "VALUES ('biz_1', 'A', 'https://a.example.com', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at) "
        "VALUES ('biz_2', 'B', '', 'qualified', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) "
        "VALUES ('cl_1', ?, 'biz_1', ?)",
        (campaign["id"], now),
    )
    db._conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) "
        "VALUES ('cl_2', ?, 'biz_2', ?)",
        (campaign["id"], now),
    )
    db._conn.execute(
        "INSERT INTO business_research (id, business_id, research_status, created_at, updated_at) "
        "VALUES ('res_1', 'biz_1', 'completed', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO jobs (id, type, status, entity_type, entity_id, created_at, updated_at) "
        "VALUES ('job_1', 'discover_campaign', 'running', 'campaign', ?, ?, ?)",
        (campaign["id"], now, now),
    )
    db._conn.execute(
        "INSERT INTO jobs (id, type, status, entity_type, entity_id, created_at, updated_at) "
        "VALUES ('job_2', 'discover_campaign', 'failed', 'campaign', ?, ?, ?)",
        (campaign["id"], now, now),
    )
    # A run that never reported back must not count as pending forever.
    old = "2026-01-01T00:00:00+00:00"
    db._conn.execute(
        "INSERT INTO jobs (id, type, status, entity_type, entity_id, created_at, updated_at) "
        "VALUES ('job_dead', 'discover_campaign', 'running', 'campaign', ?, ?, ?)",
        (campaign["id"], old, old),
    )
    # Scores still count as analysed; qualified comes from the lifecycle stage.
    db._conn.execute(
        "INSERT INTO lead_scores (id, business_id, overall_score, scored_at) "
        "VALUES ('score_1', 'biz_1', 72, ?), ('score_2', 'biz_2', 59, ?)",
        (now, now),
    )
    db._conn.commit()

    stats = await repo.get_stats(campaign["id"])

    assert stats["businesses_discovered"] == 2
    assert stats["websites_found"] == 1
    assert stats["researched"] == 1
    assert stats["qualified_leads"] == 1
    assert stats["jobs_pending"] == 1
    assert stats["jobs_failed"] == 1
    assert stats["analyzed"] == 2
    assert stats["disqualified_leads"] == 0
    assert stats["contacts_found"] == 0
    assert stats["outreach_drafts"] == 0


@pytest.mark.asyncio
async def test_get_stats_counts_analyzed_and_contacts():
    db = FakeD1()
    repo = CampaignsRepo(db)
    campaign = await repo.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )
    now = "2026-01-01T00:00:00+00:00"
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, created_at, updated_at) "
        "VALUES ('biz_a', 'A', 'https://a.example.com', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) "
        "VALUES ('cl_a', ?, 'biz_a', ?)",
        (campaign["id"], now),
    )
    db._conn.execute(
        "INSERT INTO lead_scores (id, business_id, overall_score, scored_at) "
        "VALUES ('score_a', 'biz_a', 72, ?)",
        (now,),
    )
    db._conn.execute(
        "INSERT INTO contacts (id, business_id, email, source_provider, enriched_at, created_at, updated_at) "
        "VALUES ('ct_a', 'biz_a', 'a@x.com', 'fake', ?, ?, ?)",
        (now, now, now),
    )
    db._conn.commit()

    stats = await repo.get_stats(campaign["id"])
    assert stats["analyzed"] == 1
    assert stats["contacts_found"] == 1
    # A high old score is not enough: the default stage is discovered.
    assert stats["qualified_leads"] == 0


@pytest.mark.asyncio
async def test_get_stats_counts_qualified_lead_without_research_row():
    db = FakeD1()
    repo = CampaignsRepo(db)
    campaign = await repo.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )
    now = "2026-01-01T00:00:00+00:00"
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at) "
        "VALUES ('biz_q', 'Q', 'https://q.example.com', 'qualified', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) "
        "VALUES ('cl_q', ?, 'biz_q', ?)",
        (campaign["id"], now),
    )
    db._conn.execute(
        "INSERT INTO lead_scores (id, business_id, overall_score, scored_at) "
        "VALUES ('score_q', 'biz_q', 40, ?)",
        (now,),
    )
    db._conn.commit()

    stats = await repo.get_stats(campaign["id"])
    # Stage qualified counts even with a low old score and no research row.
    assert stats["qualified_leads"] == 1
    assert stats["researched"] == 0


@pytest.mark.asyncio
async def test_get_stats_qualified_ignores_contact_found_and_old_score():
    db = FakeD1()
    repo = CampaignsRepo(db)
    campaign = await repo.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )
    now = "2026-01-01T00:00:00+00:00"
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at) "
        "VALUES ('biz_cf', 'Contact', 'https://c.example.com', 'contact_found', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at) "
        "VALUES ('biz_ok', 'Ready', 'https://r.example.com', 'outreach_ready', ?, ?)",
        (now, now),
    )
    db._conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) "
        "VALUES ('cl_cf', ?, 'biz_cf', ?), ('cl_ok', ?, 'biz_ok', ?)",
        (campaign["id"], now, campaign["id"], now),
    )
    db._conn.execute(
        "INSERT INTO lead_scores (id, business_id, overall_score, scored_at) "
        "VALUES ('score_cf', 'biz_cf', 90, ?), ('score_ok', 'biz_ok', 10, ?)",
        (now, now),
    )
    db._conn.commit()

    stats = await repo.get_stats(campaign["id"])
    assert stats["qualified_leads"] == 1


@pytest.mark.asyncio
async def test_full_round_trip_create_get_update_status():
    repo = CampaignsRepo(FakeD1())

    created = await repo.create(
        name="Roofers", industry="roofing", geography={"country": "US"}, filters={"max_results": 10}
    )
    other = await repo.create(
        name="Keep", industry="roofing", geography={"country": "US"}, filters={}
    )
    fetched = await repo.get(created["id"])
    assert fetched == created

    await repo.update_status(created["id"], "paused")
    refreshed = await repo.get(created["id"])
    assert refreshed["status"] == "paused"
    untouched = await repo.get(other["id"])
    assert untouched["status"] == "draft"
    assert untouched["name"] == "Keep"
