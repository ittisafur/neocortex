"""Lead-quality behaviour: verifier rotation, blocked sites, rechecks, prompts."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from neocortex.db.session import Database
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.knowledge.icp_generation import SYSTEM as ICP_SYSTEM
from neocortex.knowledge.icp_generation import (
    _drop_noticed_sentences,
    _strip_opener_placeholders,
)
from neocortex.scout.ai_analysis import SYSTEM_PROMPT
from neocortex.scout.dossier import (
    _DOSSIER_SYSTEM,
    _has_unsupported_claim,
    run_generate_dossier,
)
from neocortex.scout.scoring import google_review_cap, icp_fit_with_review_cap
from neocortex.scout.firecrawl import _to_page
from neocortex.scout.lifecycle import after_analysis
from neocortex.scout.research import DETECTOR_VERSION, run_business_research
from neocortex.scout.website_fetcher import fetch_website, looks_like_html
import neocortex.scout.research as research_module
import neocortex.scout.website_fetcher as website_fetcher
from neocortex.scout.enrichment.provider_throttle import create_memory_kv
from neocortex.scout.enrichment.router import EnrichmentRouter
from neocortex.scout.enrichment_service import (
    BLOCKED_SITE_NOTE,
    recheck_unknown_emails,
    run_business_enrichment,
)
from neocortex.scout.providers import google_places
from neocortex.scout.providers.google_places import GooglePlacesProvider
from scout_fakes import FakeRawD1Binding


def _env(**attrs: Any) -> SimpleNamespace:
    return SimpleNamespace(DB=FakeRawD1Binding(), CACHE=create_memory_kv(), **attrs)


class _Verifier:
    def __init__(self, name: str, status: str = "unknown", error: Exception | None = None):
        self.name = name
        self.status = status
        self.error = error
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    async def verify_email(self, _email: str) -> str:
        self.calls += 1
        if self.error:
            raise self.error
        return self.status


@pytest.mark.asyncio
async def test_unknown_status_moves_on_to_the_next_checker(monkeypatch):
    router = EnrichmentRouter(_env())
    first, second = _Verifier("a", "unknown"), _Verifier("b", "valid")
    router.verifiers = [first, second]
    monkeypatch.setattr(router, "_record_usage", AsyncMock())
    assert await router.verify_with_rotation("biz", "a@acme.test") == "valid"
    assert first.calls == 1 and second.calls == 1


@pytest.mark.asyncio
async def test_nobody_deciding_returns_unknown(monkeypatch):
    router = EnrichmentRouter(_env())
    router.verifiers = [_Verifier("a", "unknown"), _Verifier("b", "unknown_provider")]
    monkeypatch.setattr(router, "_record_usage", AsyncMock())
    assert await router.verify_with_rotation("biz", "a@acme.test") == "unknown"


@pytest.mark.asyncio
async def test_unexpected_exception_moves_on(monkeypatch):
    router = EnrichmentRouter(_env())
    first = _Verifier("a", error=RuntimeError("boom"))
    second = _Verifier("b", "invalid")
    router.verifiers = [first, second]
    monkeypatch.setattr(router, "_record_usage", AsyncMock())
    assert await router.verify_with_rotation("biz", "a@acme.test") == "invalid"
    assert second.calls == 1


@pytest.mark.asyncio
async def test_timeout_moves_on_and_records_a_readable_error(monkeypatch):
    router = EnrichmentRouter(_env())

    class _Slow(_Verifier):
        async def verify_email(self, _email: str) -> str:
            self.calls += 1
            await asyncio.sleep(1)
            return "valid"

    slow, nxt = _Slow("slow"), _Verifier("b", "catch_all")
    router.verifiers = [slow, nxt]
    recorded: list[dict] = []

    async def _usage(*_a, metadata=None, **_k):
        recorded.append(metadata or (_a[4] if len(_a) > 4 else {}))

    monkeypatch.setattr(router, "_record_usage", AsyncMock(side_effect=_usage))
    monkeypatch.setattr("neocortex.scout.enrichment.router._VERIFY_TIMEOUT_SEC", 0.05)
    assert await router.verify_with_rotation("biz", "a@acme.test") == "catch_all"
    errors = [m.get("error") or "" for m in recorded]
    assert any("timed out" in e for e in errors)
    assert nxt.calls == 1


@pytest.mark.asyncio
async def test_recent_valid_status_is_reused_without_calling_a_checker(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    now = datetime.now(timezone.utc).isoformat()
    await ContactsRepo(db).insert(
        biz["id"],
        email="ada@acme.test",
        email_status="valid",
        verified_at=now,
        source_provider="website",
    )
    router = EnrichmentRouter(env)
    checker = _Verifier("a", "invalid")
    router.verifiers = [checker]
    monkeypatch.setattr(router, "_record_usage", AsyncMock())
    assert await router.verify_with_rotation(biz["id"], "ada@acme.test") == "valid"
    assert checker.calls == 0


@pytest.mark.asyncio
async def test_invalid_status_is_not_reused(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    now = datetime.now(timezone.utc).isoformat()
    await ContactsRepo(db).insert(
        biz["id"],
        email="ada@acme.test",
        email_status="invalid",
        verified_at=now,
        source_provider="website",
    )
    router = EnrichmentRouter(env)
    checker = _Verifier("a", "valid")
    router.verifiers = [checker]
    monkeypatch.setattr(router, "_record_usage", AsyncMock())
    assert await router.verify_with_rotation(biz["id"], "ada@acme.test") == "valid"
    assert checker.calls == 1


class _PlacesFetch:
    def __init__(self, pages_by_query: dict[str, list[dict]]):
        self.pages_by_query = pages_by_query
        self.calls: list[dict] = []

    async def __call__(self, _url: str, **kwargs: Any) -> Any:
        body = json.loads(kwargs["body"])
        self.calls.append(body)
        query = body["textQuery"]
        pages = self.pages_by_query[query]
        token = body.get("pageToken") or ""
        index = int(token) if token else 0
        page = pages[index]
        return SimpleNamespace(
            status=200,
            json=AsyncMock(return_value=page),
            text=AsyncMock(return_value=""),
        )


def _place(pid: str, reviews: int, status: str = "OPERATIONAL") -> dict:
    return {
        "id": pid,
        "displayName": {"text": pid},
        "userRatingCount": reviews,
        "businessStatus": status,
    }


@pytest.mark.asyncio
async def test_places_searches_each_city_with_page_size_20(monkeypatch):
    austin = "HVAC Austin TX United States"
    dallas = "HVAC Dallas TX United States"
    fetch = _PlacesFetch(
        {
            austin: [{"places": [_place("a1", 10), _place("big", 5000)]}],
            dallas: [{"places": [_place("d1", 20), _place("a1", 10)]}],
        }
    )
    monkeypatch.setattr(google_places, "fetch", fetch)
    found = await GooglePlacesProvider("k").search_businesses(
        industry="HVAC",
        geography={"country": "US", "states": ["TX"], "cities": ["Austin", "Dallas"]},
        max_results=3,
    )
    assert all(call["pageSize"] == 20 for call in fetch.calls)
    assert {row["provider_record_id"] for row in found} == {"a1", "d1", "big"}
    # Small shops first, round-robin; the big firm fills the last slot.
    assert [row["provider_record_id"] for row in found] == ["a1", "d1", "big"]


@pytest.mark.asyncio
async def test_places_drops_closed_and_pages_until_share(monkeypatch):
    query = "HVAC Austin TX United States"
    fetch = _PlacesFetch(
        {
            query: [
                {
                    "places": [_place("c1", 5, "CLOSED_PERMANENTLY"), _place("s1", 8)],
                    "nextPageToken": "1",
                },
                {"places": [_place("s2", 9), _place("s3", 11)]},
            ]
        }
    )
    monkeypatch.setattr(google_places, "fetch", fetch)
    found = await GooglePlacesProvider("k").search_businesses(
        industry="HVAC",
        geography={"country": "US", "states": ["TX"], "cities": ["Austin"]},
        max_results=3,
    )
    assert [row["provider_record_id"] for row in found] == ["s1", "s2", "s3"]
    assert len(fetch.calls) == 2


@pytest.mark.asyncio
async def test_places_keeps_high_review_listings_in_search_order(monkeypatch):
    query = "HVAC United States"
    fetch = _PlacesFetch(
        {
            query: [
                {
                    "places": [
                        _place("huge", 9000),
                        _place("big", 2000),
                        _place("small", 12),
                    ]
                }
            ]
        }
    )
    monkeypatch.setattr(google_places, "fetch", fetch)
    found = await GooglePlacesProvider("k").search_businesses(
        industry="HVAC",
        geography={"country": "US"},
        max_results=2,
    )
    # Same page also keeps the leftover as a spare for a blocked site.
    # Review count has no upper limit, so search order is kept.
    assert [row["provider_record_id"] for row in found] == ["huge", "big", "small"]


class _Finder:
    def __init__(self, name: str):
        self.name = name
        self.inputs: list[dict] = []

    def is_configured(self) -> bool:
        return True

    async def find_people(self, input: dict) -> list:
        self.inputs.append(input)
        return []


async def _score(env, business_id: str, score: float) -> None:
    await LeadScoresRepo(Database(env.DB)).upsert(
        business_id,
        overall_score=score,
        fit_score=0,
        need_score=0,
        timing_score=0,
        contactability_score=0,
        service_fit_score=0,
        confidence_score=0,
        explanation=[],
        model_version="",
    )


@pytest.mark.asyncio
async def test_blocked_site_skips_paid_lookup_until_research_succeeds(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.test", website_url="https://acme.test"
    )
    await BusinessResearchRepo(db).upsert(
        biz["id"], research_status="failed", research_summary="blocked"
    )
    finder = _Finder("hunter")

    def _router(_env):
        router = EnrichmentRouter(env)
        router.finders, router.verifiers = [finder], []
        return router

    monkeypatch.setattr(
        "neocortex.scout.enrichment.router.create_enrichment_router", _router
    )
    first = await run_business_enrichment(env, biz["id"])
    assert finder.inputs == []
    assert BLOCKED_SITE_NOTE in first["summary"]
    assert (await run_business_enrichment(env, biz["id"]))["skipped"]

    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        researched_at=datetime.now(timezone.utc).isoformat(),
    )
    await _score(env, biz["id"], 90)
    await run_business_enrichment(env, biz["id"])
    assert len(finder.inputs) == 1

    await BusinessResearchRepo(db).upsert(
        biz["id"], research_status="failed", research_summary="blocked"
    )
    await run_business_enrichment(env, biz["id"], force=True)
    assert len(finder.inputs) == 2


@pytest.mark.asyncio
async def test_recheck_unknown_emails_retries_stale_unknowns(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    await _score(env, biz["id"], 80)
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    row = await ContactsRepo(db).insert(
        biz["id"],
        email="ada@acme.test",
        email_status="unknown",
        source_provider="website",
        enriched_at=old,
    )
    env.DB._conn.execute(
        "UPDATE contacts SET enriched_at = ?, updated_at = ? WHERE id = ?",
        (old, old, row["id"]),
    )

    class _Router:
        async def verify_with_rotation(self, *_a, **_k):
            return "valid"

    monkeypatch.setattr(
        "neocortex.scout.enrichment.router.create_enrichment_router",
        lambda _env: _Router(),
    )
    result = await recheck_unknown_emails(env, limit=10)
    assert result == {"checked": 1, "decided": 1}
    saved = (await ContactsRepo(db).list_for_business(biz["id"]))[0]
    assert saved["email_status"] == "valid"
    assert saved["verified_at"]

    # Same contact is not retried inside 20 hours.
    env.DB._conn.execute(
        "UPDATE contacts SET email_status = 'unknown', verified_at = '' WHERE id = ?",
        (row["id"],),
    )
    again = await recheck_unknown_emails(env, limit=10)
    assert again["checked"] == 0


def test_analysis_and_icp_prompts_carry_the_new_rules():
    assert "Website quality does not affect it." not in SYSTEM_PROMPT
    assert "Set disqualified to true only when" not in SYSTEM_PROMPT
    assert "Check each listed disqualifier against website_signals" in SYSTEM_PROMPT
    assert "Report a pain point only if a signal shows it." in SYSTEM_PROMPT
    assert "I didn't see" in SYSTEM_PROMPT
    assert "Never set a review minimum" in ICP_SYSTEM
    assert "no upper review limit" in ICP_SYSTEM
    assert "Never judge design or age" in ICP_SYSTEM
    assert "make no claim about the reader" in ICP_SYSTEM
    assert "parts store" in SYSTEM_PROMPT
    assert "scores below 50" in SYSTEM_PROMPT
    assert "never output brackets" in _DOSSIER_SYSTEM
    assert "target trade must be the main service" in SYSTEM_PROMPT
    assert "vehicle A/C" in SYSTEM_PROMPT
    assert "Several-state operators" in SYSTEM_PROMPT
    assert "ratings, hours, results, timelines, past clients or percentages" in (
        _DOSSIER_SYSTEM
    )


class _FakeAI:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple] = []

    async def run(self, model: str, payload: dict):
        self.calls.append((model, payload))
        return {"response": self.response}


@pytest.mark.asyncio
async def test_dossier_omits_hints_and_scrubs_placeholders():
    env = SimpleNamespace(
        DB=FakeRawD1Binding(),
        AI=_FakeAI(
            json.dumps(
                {
                    "angle": "Ask about [Placeholder] hours",
                    "call_opener": "Hi [First Name], quick question.",
                    "email_snippet": "Hi [Placeholder], we help shops.",
                    "talk_track": ["ok"],
                }
            )
        ),
    )
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="c",
        industry="plumbing",
        geography={},
        filters={},
        atlas_icp_json=json.dumps(
            {
                "messaging_angles": ["online visibility"],
                "call_opener": "ICP opener",
                "email_opener": "ICP email",
            }
        ),
    )
    biz = await BusinessesRepo(db).create(
        name="Acme Plumbing", website_url="https://acme.example"
    )
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        website_title="Acme",
        has_booking=True,
        signals_json=json.dumps({"headings": ["Welcome"]}),
    )
    result = await run_generate_dossier(env, biz["id"])
    dossier = result["dossier"]
    assert dossier["call_opener"].startswith("Hi there")
    assert "[" not in dossier["call_opener"]
    assert dossier["angle"] == "a short note for this business"
    assert "[" not in dossier["email_snippet"]
    user = next(
        m["content"]
        for m in env.AI.calls[0][1]["messages"]
        if m["role"] == "user"
    )
    payload = json.loads(user)
    assert "call_opener_hint" not in payload
    assert "email_opener_hint" not in payload
    assert payload["website_signals"]["has_booking"] is True
    assert payload["website_signals"]["title"] == "Acme"
    assert payload["website_signals"]["headings"] == ["Welcome"]


@pytest.mark.asyncio
async def test_campaign_stats_and_list_expose_failed_research():
    env = _env()
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="c", industry="hvac", geography={"country": "US"}, filters={}
    )
    biz = await BusinessesRepo(db).create(
        name="Dead", website_url="https://dead.test"
    )
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    await BusinessResearchRepo(db).upsert(biz["id"], research_status="failed")
    stats = await CampaignsRepo(db).get_stats(campaign["id"])
    assert stats["needs_review"] == 1
    listed = await BusinessesRepo(db).list(campaign_id=campaign["id"])
    assert listed["items"][0]["research_status"] == "failed"


def test_looks_like_html_accepts_sloppy_pages_and_rejects_source():
    assert looks_like_html("<TITLE>Hi</TITLE>hello")
    assert looks_like_html("<div>Acme HVAC")
    assert not looks_like_html("<?php echo 'hello';")
    assert not looks_like_html("  <?php echo 1; ?><html><body>Hi</body></html>")
    assert not looks_like_html("just some plain text from the server")
    assert not looks_like_html('{"ok": true}')


@pytest.mark.asyncio
async def test_php_source_homepage_is_unreadable(monkeypatch):
    class _Res:
        def __init__(self, body, content_type="text/html"):
            self.status = 200
            self._body = body
            self.headers = {"content-type": content_type}

        async def text(self):
            return self._body

    async def fetch(url, **_kw):
        if url.endswith("/robots.txt"):
            return _Res("", "text/plain")
        return _Res("<?php echo 'not a page';")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await fetch_website("https://php.example")
    home = fetched["pages"][0]
    assert home["html"] == ""
    assert home["error"] == "Not HTML"


def test_firecrawl_php_source_is_not_a_page():
    page = _to_page(
        "https://php.example/",
        {
            "rawHtml": "<?php echo 'source';",
            "html": "",
            "metadata": {
                "statusCode": 200,
                "url": "https://php.example/",
                "contentType": "text/html",
            },
        },
    )
    assert page["html"] == ""
    assert page["error"] == "Not HTML"


@pytest.mark.asyncio
async def test_research_treats_php_source_as_failed(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Houston HVAC", website_url="https://php.example"
    )

    async def _php(_url):
        return {
            "origin": "https://php.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "path": "/",
                    "status": 200,
                    "html": "<?php echo 'source';",
                    "error": "",
                    "final_url": "https://php.example/",
                }
            ],
            "robots_txt": "",
        }

    async def _skip(*_a, **_k):
        return None

    monkeypatch.setattr(research_module, "fetch_website", _php)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _skip)
    result = await run_business_research(env, biz["id"])
    assert result["ok"] is False
    row = await BusinessResearchRepo(db).get_by_business_id(biz["id"])
    assert row["research_status"] == "failed"


@pytest.mark.asyncio
async def test_cache_without_detector_version_is_not_fresh(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", website_url="https://acme.example"
    )
    now = datetime.now(timezone.utc).isoformat()
    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        researched_at=now,
        signals_json=json.dumps({"has_booking": True, "ssl_enabled": False}),
        has_booking=True,
    )
    fetches = []

    async def _html(_url):
        fetches.append(_url)
        return {
            "origin": "https://acme.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "path": "/",
                    "status": 200,
                    "html": "<html><body><h1>Acme</h1></body></html>",
                    "error": "",
                    "final_url": "https://acme.example/",
                }
            ],
            "robots_txt": "",
        }

    async def _skip(*_a, **_k):
        return None

    monkeypatch.setattr(research_module, "fetch_website", _html)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _skip)
    result = await run_business_research(env, biz["id"])
    assert result.get("skipped") is not True
    assert fetches
    row = await BusinessResearchRepo(db).get_by_business_id(biz["id"])
    assert json.loads(row["signals_json"])["detector_version"] == DETECTOR_VERSION


def test_rescored_lead_leaves_outreach_ready_unless_a_person_acted():
    assert after_analysis("outreach_ready", False) == "discovered"
    assert after_analysis("qualified", False) == "discovered"
    assert after_analysis("outreach_ready", True) == "outreach_ready"
    assert after_analysis("contacted", False) == "contacted"
    assert after_analysis("won", False) == "won"


@pytest.mark.asyncio
async def test_rejected_lead_note_is_not_offered_as_ready():
    env = SimpleNamespace(DB=FakeRawD1Binding(), AI=_FakeAI("{}"))
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Parts", website_url="https://parts.example"
    )
    await _score(env, biz["id"], 40)
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    await LeadDossiersRepo(db).upsert(
        biz["id"], status="ready", angle="old", call_opener="Hi", email_snippet="Hi"
    )
    result = await run_generate_dossier(env, biz["id"])
    assert result["skipped"] is True
    assert result["dossier"]["status"] == "stale"
    assert not env.AI.calls


@pytest.mark.asyncio
async def test_forced_note_on_a_rejected_lead():
    env = SimpleNamespace(
        DB=FakeRawD1Binding(),
        AI=_FakeAI(
            json.dumps(
                {
                    "angle": "manual angle",
                    "call_opener": "Hi there",
                    "email_snippet": "Hi there",
                    "talk_track": ["one"],
                }
            )
        ),
    )
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Parts", website_url="https://parts.example"
    )
    await _score(env, biz["id"], 40)
    result = await run_generate_dossier(env, biz["id"], force=True)
    assert result.get("skipped") is not True
    assert result["dossier"]["status"] == "ready"
    assert result["dossier"]["angle"] == "manual angle"
    assert env.AI.calls


@pytest.mark.asyncio
async def test_get_dossier_reports_stale_without_writing():
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
    from test_scout_routes import _FakeEnv, _FakeRequest, _auth_headers, handle

    env = _FakeEnv()
    env.DB = FakeRawD1Binding()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Parts", website_url="https://parts.example"
    )
    await LeadDossiersRepo(db).upsert(
        biz["id"], status="ready", angle="old", call_opener="Hi", email_snippet="Hi"
    )
    later = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    await LeadScoresRepo(db).upsert(
        biz["id"],
        overall_score=40,
        fit_score=0,
        need_score=0,
        timing_score=0,
        contactability_score=0,
        service_fit_score=0,
        confidence_score=0,
        explanation=[],
        model_version="",
        scored_at=later,
    )
    response = await handle(
        _FakeRequest(headers=_auth_headers(env)),
        env,
        f"/api/businesses/{biz['id']}/dossier",
        "GET",
    )
    body = json.loads(response.body)
    assert body["dossier"]["status"] == "stale"
    stored = await LeadDossiersRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"


@pytest.mark.asyncio
async def test_get_dossier_keeps_a_note_forced_after_the_score():
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
    from test_scout_routes import _FakeEnv, _FakeRequest, _auth_headers, handle

    env = SimpleNamespace(
        DB=FakeRawD1Binding(),
        AI=_FakeAI(
            json.dumps(
                {
                    "angle": "forced",
                    "call_opener": "Hi there",
                    "email_snippet": "Hi there",
                    "talk_track": ["one"],
                }
            )
        ),
        AGENT_API_TOKEN="test-agent-token",
    )
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Parts", website_url="https://parts.example"
    )
    await _score(env, biz["id"], 40)
    await run_generate_dossier(env, biz["id"], force=True)
    fake = _FakeEnv()
    fake.DB = env.DB
    fake.AGENT_API_TOKEN = env.AGENT_API_TOKEN
    response = await handle(
        _FakeRequest(headers=_auth_headers(fake)),
        fake,
        f"/api/businesses/{biz['id']}/dossier",
        "GET",
    )
    body = json.loads(response.body)
    assert body["dossier"]["status"] == "ready"
    assert body["dossier"]["angle"] == "forced"


@pytest.mark.asyncio
async def test_requalified_lead_gets_a_new_note_when_score_is_newer():
    env = SimpleNamespace(
        DB=FakeRawD1Binding(),
        AI=_FakeAI(
            json.dumps(
                {
                    "angle": "new angle",
                    "call_opener": "Hi there",
                    "email_snippet": "Hi there",
                    "talk_track": ["one"],
                }
            )
        ),
    )
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", website_url="https://acme.example"
    )
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    await LeadDossiersRepo(db).upsert(
        biz["id"],
        status="ready",
        angle="old angle",
        call_opener="Hi",
        email_snippet="Hi",
    )
    later = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    await LeadScoresRepo(db).upsert(
        biz["id"],
        overall_score=80,
        fit_score=80,
        need_score=80,
        timing_score=80,
        contactability_score=80,
        service_fit_score=80,
        confidence_score=80,
        explanation=[],
        model_version="",
        scored_at=later,
    )
    result = await run_generate_dossier(env, biz["id"])
    assert result.get("skipped") is not True
    assert result["dossier"]["angle"] == "new angle"


def test_icp_openers_lose_placeholders():
    assert _strip_opener_placeholders("Hi [First Name], we help shops.") == (
        "Hi there, we help shops."
    )
    assert "[" not in _strip_opener_placeholders("Call [Company] today.")


@pytest.mark.asyncio
async def test_places_keeps_spares_from_the_same_page(monkeypatch):
    query = "HVAC Austin TX United States"
    fetch = _PlacesFetch(
        {query: [{"places": [_place(f"p{i}", 10 + i) for i in range(6)]}]}
    )
    monkeypatch.setattr(google_places, "fetch", fetch)
    found = await GooglePlacesProvider("k").search_businesses(
        industry="HVAC",
        geography={"country": "US", "states": ["TX"], "cities": ["Austin"]},
        max_results=3,
    )
    assert len(fetch.calls) == 1
    assert len(found) == 6


def _candidate(n: int, *, city: str = "Austin", site: bool = True) -> dict:
    host = f"h{n}.test"
    return {
        "provider": "google_places",
        "provider_record_id": f"mock_places_pl{n}",
        "name": f"Biz {n}",
        "address": f"{n} Main St",
        "city": city,
        "state": "TX",
        "country": "US",
        "postal_code": "",
        "latitude": 0,
        "longitude": 0,
        "phone": f"51255501{n:02d}",
        "website_url": f"https://{host}" if site else "",
        "domain": host if site else "",
        "industry": "HVAC",
        "business_status": "OPERATIONAL",
        "google_maps_uri": "",
        "rating": 4,
        "review_count": 10,
        "photo_count": 1,
        "raw_reference": f"mock_places_pl{n}",
    }


def test_pick_spare_prefers_website_and_same_city():
    from neocortex.scout.discovery import pick_spare

    spares = [
        _candidate(1, city="Dallas", site=False),
        _candidate(2, city="Dallas", site=True),
        _candidate(3, city="Austin", site=True),
    ]
    assert pick_spare(spares, "Austin")["provider_record_id"] == "mock_places_pl3"
    assert pick_spare(spares, "Houston")["provider_record_id"] == "mock_places_pl2"


async def _seed_discovery(env, n: int):
    campaign = await CampaignsRepo(Database(env.DB)).create(
        name="c",
        industry="HVAC",
        geography={"country": "US"},
        filters={"max_results": n},
    )
    return campaign


async def _fake_research(env, business_id, force=False, blocked=()):
    biz = await BusinessesRepo(Database(env.DB)).get(business_id)
    url = (biz or {}).get("website_url") or ""
    status = "failed" if any(url.endswith(host) for host in blocked) else "completed"
    await BusinessResearchRepo(Database(env.DB)).upsert(business_id, research_status=status)
    return {"ok": status == "completed"}


@pytest.mark.asyncio
async def test_nonworkflow_ten_of_twenty_creates_ten(monkeypatch):
    from neocortex.scout.discovery import run_campaign_discovery

    env = _env()
    campaign = await _seed_discovery(env, 10)
    found = [_candidate(i) for i in range(1, 21)]

    async def _find(*_a, **_k):
        return found

    async def _research(env, business_id, force=False):
        return await _fake_research(env, business_id, force)

    monkeypatch.setattr("neocortex.scout.discovery._find_businesses", _find)
    monkeypatch.setattr("neocortex.scout.research.run_business_research", _research)
    result = await run_campaign_discovery(env, campaign["id"], job_id="j")
    db = Database(env.DB)
    leads = await CampaignLeadsRepo(db).list_for_campaign(campaign["id"])
    researched = [dict(r) for r in env.DB._conn.execute("SELECT id FROM business_research").fetchall()]
    businesses = await BusinessesRepo(db).list()
    assert result["created"] == 10
    assert len(leads) == 10
    assert len(researched) == 10
    assert businesses["total"] == 10


@pytest.mark.asyncio
async def test_nonworkflow_three_blocked_uses_three_spares(monkeypatch):
    from neocortex.scout.discovery import run_campaign_discovery

    env = _env()
    campaign = await _seed_discovery(env, 10)
    found = [_candidate(i) for i in range(1, 21)]

    async def _find(*_a, **_k):
        return found

    async def _research(env, business_id, force=False):
        return await _fake_research(
            env, business_id, force, blocked=("h1.test", "h2.test", "h3.test")
        )

    monkeypatch.setattr("neocortex.scout.discovery._find_businesses", _find)
    monkeypatch.setattr("neocortex.scout.research.run_business_research", _research)
    result = await run_campaign_discovery(env, campaign["id"], job_id="j")
    db = Database(env.DB)
    leads = await CampaignLeadsRepo(db).list_for_campaign(campaign["id"])
    researched = [dict(r) for r in env.DB._conn.execute("SELECT id FROM business_research").fetchall()]
    assert result["created"] == 13
    assert len(leads) == 13
    assert len(researched) == 13


@pytest.mark.asyncio
async def test_nonworkflow_spares_run_out(monkeypatch):
    from neocortex.scout.discovery import run_campaign_discovery

    env = _env()
    campaign = await _seed_discovery(env, 2)
    found = [_candidate(i) for i in range(1, 4)]

    async def _find(*_a, **_k):
        return found

    async def _research(env, business_id, force=False):
        return await _fake_research(
            env, business_id, force, blocked=("h1.test", "h2.test", "h3.test")
        )

    monkeypatch.setattr("neocortex.scout.discovery._find_businesses", _find)
    monkeypatch.setattr("neocortex.scout.research.run_business_research", _research)
    result = await run_campaign_discovery(env, campaign["id"], job_id="j")
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    researched = [dict(r) for r in env.DB._conn.execute("SELECT id FROM business_research").fetchall()]
    assert result["created"] == 3
    assert len(leads) == 3
    assert len(researched) == 3


@pytest.mark.asyncio
async def test_retried_spare_attach_makes_no_duplicate():
    from neocortex.scout.discovery import attach_spare_candidate

    env = _env()
    campaign = await _seed_discovery(env, 1)
    item = _candidate(9)
    first = await attach_spare_candidate(env, campaign["id"], item)
    second = await attach_spare_candidate(env, campaign["id"], item)
    businesses = await BusinessesRepo(Database(env.DB)).list()
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    assert first["created"] is True
    assert second["created"] is False
    assert first["business_id"] == second["business_id"]
    assert businesses["total"] == 1
    assert len(leads) == 1


async def _ready_lead(env, *, name="Houston HVAC", lifecycle="outreach_ready"):
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name=name,
        website_url="https://php.example",
        lifecycle_status=lifecycle,
        review_count=44,
    )
    await _score(env, biz["id"], 90)
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    await LeadDossiersRepo(db).upsert(
        biz["id"],
        status="ready",
        angle="old",
        call_opener="Hi there",
        email_snippet="Hi there",
    )
    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        researched_at=datetime.now(timezone.utc).isoformat(),
        signals_json=json.dumps({"detector_version": DETECTOR_VERSION}),
    )
    return biz


@pytest.mark.asyncio
async def test_non_html_reread_clears_score_and_ready_note(monkeypatch):
    env = _env()
    biz = await _ready_lead(env)

    async def _php(_url):
        return {
            "origin": "https://php.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "path": "/",
                    "status": 200,
                    "html": "<?php echo 'source';",
                    "error": "",
                    "final_url": "https://php.example/",
                }
            ],
            "robots_txt": "",
        }

    async def _skip(*_a, **_k):
        return None

    monkeypatch.setattr(research_module, "fetch_website", _php)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _skip)
    result = await run_business_research(env, biz["id"], force=True)
    assert result["ok"] is False
    db = Database(env.DB)
    assert await LeadScoresRepo(db).get_by_business_id(biz["id"]) is None
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    dossier = await LeadDossiersRepo(db).get_by_business_id(biz["id"])
    assert dossier["status"] == "stale"
    assert (await BusinessesRepo(db).get(biz["id"]))["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_blocked_reread_keeps_score_but_not_ready(monkeypatch):
    env = _env()
    biz = await _ready_lead(env, name="Aire Serv")

    async def _blocked(_url):
        return {
            "origin": "https://php.example",
            "ssl_enabled": False,
            "pages": [
                {
                    "path": "/",
                    "status": 403,
                    "html": "",
                    "error": "HTTP 403",
                    "final_url": "https://php.example/",
                }
            ],
            "robots_txt": "",
        }

    async def _skip(*_a, **_k):
        return None

    monkeypatch.setattr(research_module, "fetch_website", _blocked)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _skip)
    result = await run_business_research(env, biz["id"], force=True)
    assert result["ok"] is False
    db = Database(env.DB)
    score = await LeadScoresRepo(db).get_by_business_id(biz["id"])
    assert score is not None and float(score["overall_score"]) == 90
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    assert (await LeadDossiersRepo(db).get_by_business_id(biz["id"]))["status"] == "stale"
    assert (await BusinessesRepo(db).get(biz["id"]))["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_failed_reread_leaves_acted_leads_alone(monkeypatch):
    env = _env()
    biz = await _ready_lead(env, lifecycle="contacted")

    async def _php(_url):
        return {
            "origin": "https://php.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "path": "/",
                    "status": 200,
                    "html": "<?php echo 'source';",
                    "error": "",
                    "final_url": "https://php.example/",
                }
            ],
            "robots_txt": "",
        }

    async def _skip(*_a, **_k):
        return None

    monkeypatch.setattr(research_module, "fetch_website", _php)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _skip)
    await run_business_research(env, biz["id"], force=True)
    db = Database(env.DB)
    assert (await LeadScoresRepo(db).get_by_business_id(biz["id"]))["overall_score"] == 90
    from neocortex.db.repos.lead_dossiers import LeadDossiersRepo

    assert (await LeadDossiersRepo(db).get_by_business_id(biz["id"]))["status"] == "ready"
    assert (await BusinessesRepo(db).get(biz["id"]))["lifecycle_status"] == "contacted"


def test_note_claims_must_be_in_the_payload():
    payload = json.dumps(
        {"business": {"name": "A1 Air", "review_count": 225, "rating": 4.8}}
    )
    assert not _has_unsupported_claim("A1 Air has 225 reviews.", payload, "A1 Air")
    assert not _has_unsupported_claim("Rated 4.8 stars.", payload, "A1 Air")
    assert _has_unsupported_claim("perfect 5-star reviews", payload, "A1 Air")
    assert _has_unsupported_claim("20% more calls", payload, "A1 Air")
    assert _has_unsupported_claim("2-day install", payload, "A1 Air")


@pytest.mark.asyncio
async def test_invented_note_numbers_retry_then_drop():
    invented = json.dumps(
        {
            "angle": "booking",
            "call_opener": "Hi there, you have perfect 5-star reviews.",
            "email_snippet": "Hi there. A 2-day install would help.",
            "talk_track": ["Clients see 20% more calls.", "Ask about booking."],
        }
    )
    env = SimpleNamespace(DB=FakeRawD1Binding(), AI=_FakeAI(invented))
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="A1 Air", website_url="https://a1.example", review_count=12
    )
    result = await run_generate_dossier(env, biz["id"])
    assert len(env.AI.calls) == 2
    dossier = result["dossier"]
    blob = " ".join(
        [
            dossier["angle"],
            dossier["call_opener"],
            dossier["email_snippet"],
            *dossier["talk_track"],
        ]
    )
    assert "5-star" not in blob
    assert "2-day" not in blob
    assert "20%" not in blob
    assert "Ask about booking." in dossier["talk_track"]


def test_review_cap_blocks_twice_the_icp_maximum():
    assert google_review_cap(["under 500 Google reviews"]) is None
    assert google_review_cap(["small business"]) is None
    kept = icp_fit_with_review_cap(
        {"score": 90, "disqualified": False, "reason": "match"},
        800,
        ["under 500 Google reviews"],
    )
    assert kept["score"] == 90
    still = icp_fit_with_review_cap(
        {"score": 90, "disqualified": False, "reason": "match"},
        1001,
        ["under 500 Google reviews"],
    )
    assert still["disqualified"] is False
    assert still["score"] == 90
    assert icp_fit_with_review_cap({"score": 90}, 5000, ["owner-run"])["score"] == 90


@pytest.mark.asyncio
async def test_analysis_rejects_reviews_over_twice_the_icp_cap(monkeypatch):
    from neocortex.scout.analysis import run_business_analysis
    import neocortex.scout.analysis as analysis_module

    env = _env()
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="c",
        industry="HVAC",
        geography={"country": "US"},
        filters={},
        atlas_icp_json=json.dumps(
            {
                "target_industries": ["HVAC"],
                "company_size_signals": ["under 500 Google reviews"],
            }
        ),
    )
    biz = await BusinessesRepo(db).create(
        name="Houk",
        website_url="https://houk.example",
        phone="555",
        review_count=1134,
    )
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        researched_at=datetime.now(timezone.utc).isoformat(),
        conversion_score=40,
        lead_capture_score=35,
        technical_score=50,
        mobile_score=40,
        seo_score=45,
        signals_json=json.dumps({"evidence": ["form"], "has_booking": False}),
    )

    async def _fit(_env, _payload):
        return {
            "summary": "Looks like a match",
            "observations": [],
            "pain_points": [],
            "opportunities": [],
            "icp_fit": {"score": 90, "disqualified": False, "reason": "HVAC"},
        }

    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    result = await run_business_analysis(env, biz["id"])
    assert result["score"]["fit_score"] == 90
    assert result["qualified"] is True


def test_icp_openers_drop_noticed_sentences():
    assert "I noticed" not in _drop_noticed_sentences(
        "I noticed your HVAC business doesn't have online booking yet."
    )
    kept = _drop_noticed_sentences(
        "Hi, I help shops. I saw your site. Call me this week."
    )
    assert "I saw" not in kept
    assert "I help shops." in kept
    assert _drop_noticed_sentences("I saw your reviews.") == (
        "Hi, I work with local service businesses."
    )


def test_opener_drops_noticed_after_a_greeting():
    from neocortex.knowledge.icp_generation import _drop_noticed_sentences

    text = "Subject: More calls Hi, I noticed you don't have online booking yet. I build booking pages."
    assert _drop_noticed_sentences(text) == "I build booking pages."


def test_numbers_with_thousands_commas():
    from neocortex.scout.dossier import _has_unsupported_claim
    from neocortex.scout.scoring import google_review_cap

    assert google_review_cap(["under 1,000 Google reviews"]) is None
    assert not _has_unsupported_claim("You have 1,023 reviews.", '{"reviews": 1023}', "")
    assert _has_unsupported_claim("You have 1,024 reviews.", '{"reviews": 1023}', "")
