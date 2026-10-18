"""Tests for `neocortex.scout.discovery.run_campaign_discovery`.

Uses `FakeRawD1Binding` (binding-level, see `tests/scout/conftest.py`) as
`env.DB`. No `GOOGLE_MAPS_API_KEY` is set on the fake env, so
`run_campaign_discovery` always resolves the real (now-landed-on-disk)
`MockDiscoveryProvider`, which is itself deterministic and network-free —
used directly rather than re-faked. Its exact output shape (`provider`
value, `website_url` only on even-indexed results, up to 5 results, id
format `mock_places_{slug}`) is read dynamically from the provider itself
in these tests rather than hardcoded, so a change to that shape doesn't
silently desync this file from the real implementation.

`run_campaign_discovery`'s best-effort post-discovery research call goes
through `neocortex.scout.research.run_business_research`, which in turn
calls the real `fetch_website`/`extract_signals`/`compute_deterministic_scores`
— same reasoning as `test_research.py` for why those three are
monkeypatched here too (keeps these tests offline/deterministic without
re-testing sibling modules that have their own test files).
"""

from __future__ import annotations

from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
import neocortex.scout.research as research_module
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.business_sources import BusinessSourcesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.scout.discovery import run_campaign_discovery
from neocortex.scout.providers.google_places import MockDiscoveryProvider


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)
        # No GOOGLE_MAPS_API_KEY attribute at all — mirrors a real env
        # where the secret simply isn't bound; `_resolve_provider`'s
        # `getattr` guard must fall back to the mock provider.


async def _fake_fetch_website(website_url: str) -> dict:
    return {
        "origin": website_url,
        "ssl_enabled": website_url.startswith("https://"),
        "pages": [
            {
                "url": website_url,
                "path": "/",
                "status": 200,
                "final_url": website_url,
                "content_type": "text/html",
                "html": "<html><body>Contact us! <form>Book now</form></body></html>",
                "error": "",
            }
        ],
        "robots_txt": "",
    }


def _fake_extract_signals(pages: list) -> dict:
    return {
        "website_title": "Fake Title",
        "meta_description": "",
        "headings": [],
        "has_contact_form": True,
        "has_booking": True,
        "has_chat": False,
        "has_online_payment": False,
        "has_analytics": False,
        "has_social_links": False,
        "has_phone_cta": False,
        "has_email_cta": False,
        "has_google_profile": False,
        "has_viewport_meta": False,
        "technology": [],
        "evidence": [],
    }


def _fake_compute_deterministic_scores(signals: dict, ssl_enabled: bool) -> dict:
    return {
        "conversion_score": 0.5,
        "lead_capture_score": 0.6,
        "technical_score": 0.7,
        "mobile_score": 0.5,
        "seo_score": 0.5,
    }


@pytest.fixture(autouse=True)
def _patch_research_internals(monkeypatch):
    monkeypatch.setattr(research_module, "fetch_website", _fake_fetch_website)
    monkeypatch.setattr(research_module, "extract_signals", _fake_extract_signals)
    monkeypatch.setattr(
        research_module, "compute_deterministic_scores", _fake_compute_deterministic_scores
    )
    monkeypatch.setattr(research_module, "should_analyze_with_ai", lambda scores: False)


_GEOGRAPHY = {"country": "US", "states": ["TX"], "cities": []}


async def _seed_campaign(conn, max_results: int = 4) -> dict[str, Any]:
    campaigns = CampaignsRepo(FakeD1(conn))
    return await campaigns.create(
        name="Plumbers",
        industry="plumbing",
        geography=_GEOGRAPHY,
        filters={"max_results": max_results},
    )


async def _preview_mock_results(industry: str, max_results: int) -> list[dict]:
    """Peek at exactly what the real `MockDiscoveryProvider` will return
    for the same inputs `run_campaign_discovery` will use, so assertions
    below don't hardcode its internal slug/id format."""
    return await MockDiscoveryProvider().search_businesses(
        industry=industry, geography=_GEOGRAPHY, max_results=max_results
    )


@pytest.mark.asyncio
async def test_run_campaign_discovery_creates_businesses_and_links_campaign():
    conn = _new_sqlite_conn()
    campaign = await _seed_campaign(conn, max_results=4)
    env = _FakeEnv(conn)
    preview = await _preview_mock_results("plumbing", 4)

    result = await run_campaign_discovery(env, campaign["id"], job_id="job_1")

    assert result["discovered"] == len(preview)
    assert result["created"] == len(preview)
    assert result["linked_existing"] == 0
    assert result["skipped_duplicates_in_batch"] == 0

    businesses = BusinessesRepo(FakeD1(conn))
    all_businesses = await businesses.list()
    assert all_businesses["total"] == len(preview)
    for biz in all_businesses["items"]:
        assert biz["google_place_id"].startswith("mock_places_")
        assert biz["source"] == "google_places"
        assert biz["lifecycle_status"] == "discovered"
        # Mock provider ids are explicitly skipped for GBP claim scraping.
        assert biz["gbp_claim_status"] == "unknown"
        assert biz["gbp_claim_raw_snippet"] == "mock_skip"

    leads = CampaignLeadsRepo(FakeD1(conn))
    assert len(await leads.list_for_campaign(campaign["id"])) == len(preview)

    sources = BusinessSourcesRepo(FakeD1(conn))
    for biz in all_businesses["items"]:
        assert len(await sources.list_for_business(biz["id"])) == 1


@pytest.mark.asyncio
async def test_run_campaign_discovery_marks_campaign_active():
    conn = _new_sqlite_conn()
    campaign = await _seed_campaign(conn, max_results=2)
    env = _FakeEnv(conn)

    await run_campaign_discovery(env, campaign["id"], job_id="job_1")

    campaigns = CampaignsRepo(FakeD1(conn))
    refreshed = await campaigns.get(campaign["id"])
    assert refreshed["status"] == "active"


@pytest.mark.asyncio
async def test_run_campaign_discovery_links_existing_business_instead_of_creating_duplicate():
    conn = _new_sqlite_conn()
    campaign = await _seed_campaign(conn, max_results=2)
    env = _FakeEnv(conn)
    preview = await _preview_mock_results("plumbing", 2)

    businesses = BusinessesRepo(FakeD1(conn))
    # Pre-create a business matching the mock provider's first result by
    # google_place_id, so dedupe links instead of creates.
    await businesses.create(name="Existing Co", google_place_id=preview[0]["provider_record_id"])

    result = await run_campaign_discovery(env, campaign["id"], job_id="job_1")

    assert result["created"] == len(preview) - 1
    assert result["linked_existing"] == 1

    all_businesses = await businesses.list()
    assert all_businesses["total"] == len(preview)  # no duplicate created


@pytest.mark.asyncio
async def test_run_campaign_discovery_raises_for_unknown_campaign():
    env = _FakeEnv()
    with pytest.raises(ValueError):
        await run_campaign_discovery(env, "does-not-exist", job_id="job_1")


@pytest.mark.asyncio
async def test_run_campaign_discovery_runs_research_only_for_businesses_with_website():
    """The mock provider only gives even-indexed results a `website_url`
    (see its own module docstring) — a successful discovery run should
    leave a `business_research` row behind for exactly those, via the
    best-effort direct in-process call (no Queues)."""
    conn = _new_sqlite_conn()
    campaign = await _seed_campaign(conn, max_results=4)
    env = _FakeEnv(conn)
    preview = await _preview_mock_results("plumbing", 4)
    expected_with_website = sum(1 for item in preview if item.get("website_url"))

    await run_campaign_discovery(env, campaign["id"], job_id="job_1")

    rows = await FakeD1(conn).all("SELECT * FROM business_research")
    assert len(rows) == expected_with_website
    for row in rows:
        assert row["research_status"] == "completed"
