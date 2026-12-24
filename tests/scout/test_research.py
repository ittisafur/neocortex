"""Tests for `neocortex.scout.research.run_business_research` and
`run_campaign_research`.

Uses `FakeRawD1Binding` as `env.DB` (see `tests/scout/conftest.py`'s
module docstring). The real `neocortex.scout.{website_fetcher,
website_signals,deterministic_scores}` modules landed on disk while this
phase was being built (see `conftest.py`'s docstring on how its sibling
fakes auto-disable once that happens) — rather than depend on their exact
internal behavior (real website signal detection, real scoring formulas,
which are someone else's code and may still change), these tests
`monkeypatch` the three functions `research.py` imports from them
directly (`fetch_website`, `extract_signals`, `compute_deterministic_scores`,
`should_analyze_with_ai`) with small deterministic fakes. This keeps these
tests fast, offline, and focused on `research.py`'s OWN orchestration logic
(TTL freshness, upsert field mapping, lifecycle status, `should_analyze`
gating) rather than re-testing the sibling modules' internals (which have
their own test files elsewhere in this package).
"""

from __future__ import annotations

import json

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
import neocortex.scout.research as research_module
from neocortex.scout.research import run_business_research, run_campaign_research


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)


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
    html = " ".join((p.get("html") or "") for p in pages).lower()
    return {
        "website_title": "Fake Title",
        "meta_description": "",
        "headings": [],
        "has_contact_form": "form" in html,
        "has_booking": "book" in html,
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
        "conversion_score": 0.5 if signals.get("has_contact_form") else 0.1,
        "lead_capture_score": 0.6 if signals.get("has_booking") else 0.2,
        "technical_score": 0.7 if ssl_enabled else 0.3,
        "mobile_score": 0.5,
        "seo_score": 0.5,
    }


def _fake_should_analyze_with_ai(scores: dict) -> bool:
    return (scores.get("lead_capture_score") or 0) >= 0.5


@pytest.fixture(autouse=True)
def _patch_research_internals(monkeypatch):
    monkeypatch.setattr(research_module, "fetch_website", _fake_fetch_website)
    monkeypatch.setattr(research_module, "extract_signals", _fake_extract_signals)
    monkeypatch.setattr(
        research_module, "compute_deterministic_scores", _fake_compute_deterministic_scores
    )
    monkeypatch.setattr(research_module, "should_analyze_with_ai", _fake_should_analyze_with_ai)

    # Phase 2b side effects are best-effort inline; stub them so research
    # tests stay focused on research.py's own orchestration (not AI/enrich).
    async def _noop_analysis(env, business_id, force=False, start_brief=True):
        return {"ok": True, "stubbed": True}

    async def _noop_enrichment(env, business_id, force=False):
        return {"ok": True, "stubbed": True}

    monkeypatch.setattr(
        "neocortex.scout.analysis.run_business_analysis", _noop_analysis
    )
    monkeypatch.setattr(
        "neocortex.scout.enrichment_service.run_business_enrichment", _noop_enrichment
    )


@pytest.mark.asyncio
async def test_run_business_research_raises_for_unknown_business():
    env = _FakeEnv()
    with pytest.raises(ValueError):
        await run_business_research(env, "does-not-exist")


@pytest.mark.asyncio
async def test_run_business_research_raises_when_no_website_url():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="No Website Co")

    with pytest.raises(ValueError):
        await run_business_research(env, biz["id"])


@pytest.mark.asyncio
async def test_run_business_research_completes_and_sets_lifecycle_status():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(
        name="Acme", website_url="https://acme.example.com", lifecycle_status="discovered"
    )

    result = await run_business_research(env, biz["id"])

    assert result["ok"] is True
    assert result["status"] == "completed"
    assert isinstance(result["should_analyze"], bool)

    research = BusinessResearchRepo(FakeD1(conn))
    row = await research.get_by_business_id(biz["id"])
    assert row["research_status"] == "completed"
    assert row["website_status"] == "ok"
    assert row["has_contact_form"] == 1  # fake fetch_website's HTML has a <form>
    assert row["has_booking"] == 1
    assert row["content_hash"] != ""
    assert row["researched_at"] != ""
    stored = json.loads(row["signals_json"])
    assert stored["detector_version"] == research_module.DETECTOR_VERSION
    assert "page_text" in stored
    assert "Contact us" in (stored["page_text"].get("/") or "")

    refreshed = await businesses.get(biz["id"])
    assert refreshed["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_run_business_research_records_failure_without_raising_on_fetch_error(monkeypatch):
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    async def _boom(website_url: str) -> dict:
        raise RuntimeError("DNS lookup failed")

    monkeypatch.setattr(research_module, "fetch_website", _boom)

    result = await run_business_research(env, biz["id"])

    assert result["ok"] is False
    assert result["status"] == "failed"
    assert "DNS lookup failed" in result["error"]

    research = BusinessResearchRepo(FakeD1(conn))
    row = await research.get_by_business_id(biz["id"])
    assert row["research_status"] == "failed"
    assert row["research_summary"] == "DNS lookup failed"


@pytest.mark.asyncio
async def test_run_business_research_skips_when_fresh_and_not_forced():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    first = await run_business_research(env, biz["id"])
    assert first["ok"] is True

    second = await run_business_research(env, biz["id"])
    assert second.get("skipped") is True
    assert second["reason"] == "fresh_cache"


@pytest.mark.asyncio
async def test_run_business_research_force_bypasses_freshness_cache():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    await run_business_research(env, biz["id"])
    second = await run_business_research(env, biz["id"], force=True)

    assert second.get("skipped") is not True
    assert second["ok"] is True


@pytest.mark.asyncio
async def test_run_campaign_research_only_processes_leads_with_website_url():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    businesses = BusinessesRepo(FakeD1(conn))
    leads = CampaignLeadsRepo(FakeD1(conn))

    campaign = await campaigns.create(
        name="C", industry="x", geography={"country": "US"}, filters={}
    )
    with_site = await businesses.create(name="HasSite", website_url="https://has-site.example.com")
    without_site = await businesses.create(name="NoSite")

    await leads.attach(campaign_id=campaign["id"], business_id=with_site["id"])
    await leads.attach(campaign_id=campaign["id"], business_id=without_site["id"])

    result = await run_campaign_research(env, campaign["id"])

    assert result["candidates"] == 1
    assert result["researched"] == 1

    research = BusinessResearchRepo(FakeD1(conn))
    assert await research.get_by_business_id(with_site["id"]) is not None
    assert await research.get_by_business_id(without_site["id"]) is None


@pytest.mark.asyncio
async def test_run_campaign_research_returns_zero_candidates_for_empty_campaign():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="Empty", industry="x", geography={"country": "US"}, filters={}
    )

    result = await run_campaign_research(env, campaign["id"])
    assert result == {"candidates": 0, "researched": 0}
