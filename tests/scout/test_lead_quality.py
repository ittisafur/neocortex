"""Lead-quality behaviour: verifier rotation, blocked sites, rechecks, prompts."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from neocortex.db.d1 import D1
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.knowledge.icp_generation import SYSTEM as ICP_SYSTEM
from neocortex.scout.ai_analysis import SYSTEM_PROMPT
from neocortex.scout.dossier import _DOSSIER_SYSTEM, run_generate_dossier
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
    db = D1(env.DB)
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
    db = D1(env.DB)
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
async def test_places_fills_with_smallest_big_firms(monkeypatch):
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
    assert [row["provider_record_id"] for row in found] == ["small", "big"]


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
    await LeadScoresRepo(D1(env.DB)).upsert(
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
    db = D1(env.DB)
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
    db = D1(env.DB)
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
    await db.run(
        "UPDATE contacts SET enriched_at = ?, updated_at = ? WHERE id = ?",
        old,
        old,
        row["id"],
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
    await db.run(
        "UPDATE contacts SET email_status = 'unknown', verified_at = '' WHERE id = ?",
        row["id"],
    )
    again = await recheck_unknown_emails(env, limit=10)
    assert again["checked"] == 0


def test_analysis_and_icp_prompts_carry_the_new_rules():
    assert "Website quality does not affect it." not in SYSTEM_PROMPT
    assert "Set disqualified to true only when" not in SYSTEM_PROMPT
    assert "Check each listed disqualifier against website_signals" in SYSTEM_PROMPT
    assert "Report a pain point only if a signal shows it." in SYSTEM_PROMPT
    assert "I didn't see" in SYSTEM_PROMPT
    assert "never say 'I noticed'" in ICP_SYSTEM
    assert "under 300 Google reviews" in ICP_SYSTEM
    assert "never output brackets" in _DOSSIER_SYSTEM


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
    db = D1(env.DB)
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
    db = D1(env.DB)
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
