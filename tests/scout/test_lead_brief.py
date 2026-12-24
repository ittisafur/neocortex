"""DATA-owned lead brief storage, routes, auto-run, filters and lifecycle."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import update

from scout_fakes import FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.models import LeadBrief
from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.lead_briefs import LeadBriefsRepo, encode_service_keys
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.session import Database
from neocortex.scout.brief_runner import maybe_run_lead_brief, run_lead_brief
from neocortex.scout.lead_brief import brief_input_hash
from neocortex.scout.lifecycle import after_brief

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_PLAN = SimpleNamespace(model="test/brief-model")
_CHECK_PLAN = SimpleNamespace(model="test/check-model")
_PITCH_PLAN = SimpleNamespace(model="test/pitch-model")


class FakeComplete:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_brief = False
        self.verdict = "strong"
        self.delay_hook = None

    def reset(self) -> None:
        self.calls = []
        self.fail_brief = False
        self.verdict = "strong"
        self.delay_hook = None

    @property
    def brief_calls(self) -> int:
        return sum(1 for call in self.calls if call["task"] in {"lead_brief", "fact_check"})

    async def __call__(
        self, env, *, task, messages, max_tokens=2048, operation=None, credits=1.0, **_options):
        self.calls.append({"task": task, "messages": messages, "operation": operation})
        if task == "lead_brief":
            if self.delay_hook is not None:
                await self.delay_hook()
            if self.fail_brief:
                raise RuntimeError("brief model failed")
            return json.dumps(_brief_json(self.verdict)), _PLAN
        if task == "fact_check":
            user = json.loads(messages[-1]["content"])
            payload = {
                "claims": [{"id": row["id"], "why": "cited", "verdict": "ok"} for row in user["claims"]]
            }
            return json.dumps(payload), _CHECK_PLAN
        if task == "pitch":
            return json.dumps(
                {
                    "call_opener": "Pat, I didn't see a way to book online, only the phone.",
                    "email_subject": "Booking on the shop site",
                    "email_body": "Pat, I didn't see a way to book online. A booking page would take that job.",
                    "follow_up": "The listing already shows Google reviews.",
                    "objections": [],
                    "next_step": "Reply with a time that is easy this week.",
                }
            ), _PITCH_PLAN
        raise AssertionError(f"unexpected task {task}")


FAKE = FakeComplete()


def _brief_json(verdict: str) -> dict[str, Any]:
    skip = verdict == "skip"
    return {
        "verdict": verdict,
        "verdict_score": 82 if verdict == "strong" else 40,
        "headline": "Worth a call: the listing is worth a short look.",
        "analysis": {
            "what_they_do": {
                "text": "Acme Plumbing is a plumbing business in Austin, TX, US.",
                "evidence": ["listing.name", "listing.industry", "listing.location"],
            },
            "who_they_serve": {
                "text": "The listing describes family plumbing in Austin.",
                "evidence": ["listing.name", "listing.location"],
            },
            "how_customers_reach_them": {
                "text": "A phone is on the listing. I didn't see a way to book online.",
                "evidence": ["listing.phone_present", "site.booking"],
            },
            "working": [
                {
                    "text": "The listing shows Google reviews.",
                    "evidence": ["listing.reviews"],
                }
            ],
            "missing": [
                {
                    "text": "I didn't see a way to book online.",
                    "evidence": ["site.booking"],
                }
            ],
            "unknown": ["Years in business: unknown"],
        },
        "qualification": {
            "fit": {
                "rating": "mixed" if verdict == "possible" else "good",
                "reason": "The listing industry is plumbing in Austin, TX, US.",
                "evidence": ["listing.industry", "listing.location"],
            },
            "need": {
                "rating": "good" if verdict == "strong" else "mixed",
                "reason": "I didn't see a way to book online.",
                "evidence": ["site.booking"],
            },
            "ability_to_pay": {
                "rating": "mixed",
                "reason": "I infer they can pay from the Google reviews.",
                "evidence": ["listing.reviews"],
            },
            "reachable": {
                "rating": "good",
                "reason": "A contact first name Pat with title Owner is on file, and a phone is on the listing.",
                "evidence": ["contact.first_name", "contact.title", "listing.phone_present"],
            },
            "timing": {
                "rating": "mixed",
                "reason": "The listing already shows Google reviews.",
                "evidence": ["listing.reviews"],
            },
            "blockers": [],
            "questions": [
                "Who answers the phone after hours?",
                "Have they tried online booking before?",
            ],
        },
        "services": [
            {
                "key": "booking",
                "reason": "I didn't see a way to book online.",
                "evidence": ["site.booking"],
                "confidence": 0.8,
            },
            {
                "key": "voice_agent",
                "reason": "The shop is reached by phone.",
                "evidence": ["listing.phone_present"],
                "confidence": 0.7,
            },
        ],
        "angles": []
        if skip
        else [
            {
                "id": "a1",
                "title": "Phone-only booking",
                "hook": "I didn't see a way to book online, so jobs wait on the phone.",
                "cost": "someone who wants a time still has to call or wait for a reply",
                "why_now": "",
                "service_key": "booking",
                "evidence": ["site.booking", "listing.phone_present"],
                "avoid": "Do not say they miss calls.",
            },
            {
                "id": "a2",
                "title": "Reviews without photos of the work",
                "hook": "The listing shows Google reviews.",
                "cost": "someone comparing shops sees the reviews, then little of the work",
                "why_now": "",
                "service_key": "google_profile",
                "evidence": ["listing.reviews"],
                "avoid": "",
            },
        ],
    }


@pytest.fixture(autouse=True)
def _fake_model(monkeypatch):
    FAKE.reset()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", FAKE)
    yield
    FAKE.reset()


class _FakeWorkflowInstance:
    def __init__(self, instance_id: str) -> None:
        self.id = instance_id


class _FakeWorkflowBinding:
    def __init__(self) -> None:
        self._next = 0
        self.creates = 0
        self.last_params = None

    async def create(self, params: dict | None = None) -> _FakeWorkflowInstance:
        self._next += 1
        self.creates += 1
        self.last_params = params
        return _FakeWorkflowInstance(f"wf-instance-{self._next}")


class _FakeRequest:
    def __init__(self, url: str = "", body: Any = None, headers: dict | None = None) -> None:
        self.url = url
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)
        self.LEAD_BRIEF = _FakeWorkflowBinding()
        self.RESEARCH_WORKFLOW = _FakeWorkflowBinding()
        self.ANALYZE_WORKFLOW = _FakeWorkflowBinding()
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


_SIGNALS = {
    "website_title": "Acme Plumbing Austin",
    "headings": ["Austin plumber", "Call today"],
    "has_contact_form": False,
    "has_booking": False,
    "has_chat": False,
    "has_online_payment": False,
    "has_analytics": False,
    "has_phone_cta": True,
    "has_email_cta": False,
    "has_google_profile": False,
    "has_viewport_meta": True,
    "technology": ["WordPress"],
    "page_text": {"/": "Acme Plumbing serves Austin. Call today."},
}


async def _seed_research(db, business_id: str) -> None:
    await BusinessResearchRepo(db).upsert(
        business_id,
        research_status="completed",
        researched_at="2026-01-01T00:00:00+00:00",
        website_status="ok",
        website_title="Acme Plumbing Austin",
        conversion_score=40,
        lead_capture_score=35,
        technical_score=50,
        mobile_score=40,
        seo_score=45,
        has_contact_form=0,
        has_booking=0,
        has_phone_cta=1,
        signals_json=json.dumps(_SIGNALS),
        evidence_json=json.dumps(["phone cta"]),
    )


async def _biz(db, **kwargs):
    claim = kwargs.pop("gbp_claim_status", "claimed")
    seed_research = kwargs.pop("seed_research", True)
    seed_contact = kwargs.pop("seed_contact", True)
    defaults = dict(
        name="Acme Plumbing",
        industry="plumbing",
        description="Family plumbing in Austin",
        city="Austin",
        state="TX",
        country="US",
        website_url="https://acme.example",
        phone="555-0100",
        review_count=80,
        rating=4.5,
        photo_count=3,
    )
    defaults.update(kwargs)
    created = await BusinessesRepo(db).create(**defaults)
    if claim:
        await BusinessesRepo(db).update_gbp_claim(
            created["id"],
            claim_status=claim,
            business_status=str(created.get("business_status") or ""),
            snippet="",
            rating=float(created.get("rating") or 0),
            review_count=int(created.get("review_count") or 0),
            photo_count=int(created.get("photo_count") or 0),
        )
        created = await BusinessesRepo(db).get(created["id"])
        assert created is not None
    if seed_research and created.get("website_url"):
        await _seed_research(db, created["id"])
    if seed_contact:
        await ContactsRepo(db).insert(
            created["id"],
            full_name="Pat Owner",
            first_name="Pat",
            title="Owner",
            email="owner@acme.example",
            phone="555-0100",
            source_provider="manual",
            is_primary=True,
        )
    return created


def test_encode_service_keys_is_searchable():
    assert encode_service_keys([{"key": "website"}, {"key": "seo"}]) == ",website,seo,"
    assert encode_service_keys([{"key": "voice_agent"}]) == ",voice_agent,"
    assert encode_service_keys([]) == ""


def test_after_brief_only_strong_qualifies():
    assert after_brief("discovered", "strong") == "qualified"
    assert after_brief("discovered", "possible") == "discovered"
    assert after_brief("qualified", "skip") == "discovered"
    assert after_brief("contacted", "strong") == "contacted"
    assert after_brief("outreach_ready", "strong") == "outreach_ready"


def test_hash_ignores_lifecycle_timestamps_summaries_and_scores():
    business = {
        "id": "biz_1",
        "name": "Acme Plumbing",
        "industry": "plumbing",
        "city": "Austin",
        "state": "TX",
        "country": "US",
        "website_url": "https://acme.example",
        "phone": "555-0100",
        "review_count": 80,
        "rating": 4.5,
        "photo_count": 3,
        "lifecycle_status": "discovered",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    research = {
        "research_status": "completed",
        "website_status": "ok",
        "website_title": "Acme Plumbing Austin",
        "signals_json": json.dumps(_SIGNALS),
        "research_summary": "Title: Acme",
        "conversion_score": 40,
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    contacts = [
        {
            "first_name": "Pat",
            "title": "Owner",
            "email": "owner@acme.example",
            "phone": "555-0100",
            "is_primary": 1,
        }
    ]
    first = brief_input_hash(
        business=business, research=research, contacts=contacts, enrichment=None, profile=None, icp=None
    )
    business2 = dict(business)
    business2["lifecycle_status"] = "qualified"
    business2["updated_at"] = "2026-06-01T00:00:00+00:00"
    research2 = dict(research)
    research2["research_summary"] = "changed summary"
    research2["conversion_score"] = 99
    research2["updated_at"] = "2026-06-01T00:00:00+00:00"
    second = brief_input_hash(
        business=business2,
        research=research2,
        contacts=contacts,
        enrichment=None,
        profile=None,
        icp=None,
    )
    assert first == second
    business3 = dict(business)
    business3["name"] = "Acme Plumbing LLC"
    assert (
        brief_input_hash(
            business=business3,
            research=research,
            contacts=contacts,
            enrichment=None,
            profile=None,
            icp=None,
        )
        != first
    )


@pytest.mark.asyncio
async def test_run_lead_brief_stores_ready_row_and_qualifies_strong():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    result = await run_lead_brief(env, biz["id"])
    brief = result["brief"]
    assert brief["status"] == "ready"
    assert brief["verdict"] == "strong"
    assert isinstance(brief["analysis"]["what_they_do"], dict)
    assert brief["analysis"]["what_they_do"]["text"]
    assert brief["angles"][0]["cost"]
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["headline"]
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "qualified"
    assert FAKE.brief_calls == 2


@pytest.mark.asyncio
async def test_unchanged_hash_skips_a_second_model_call():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    after_first = await BusinessesRepo(db).get(biz["id"])
    assert after_first["lifecycle_status"] == "qualified"
    again = await run_lead_brief(env, biz["id"])
    assert again.get("skipped") is True
    assert again.get("reason") == "unchanged"
    assert FAKE.brief_calls == 2
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"


@pytest.mark.asyncio
async def test_unchanged_input_keeps_pitch_and_makes_zero_calls():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    pitched = await run_lead_brief(env, biz["id"], mode="pitch", angle_id="a1")
    assert pitched["brief"]["pitch"]["angle_id"] == "a1"
    calls_after_pitch = len(FAKE.calls)
    again = await run_lead_brief(env, biz["id"])
    assert again.get("skipped") is True
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["pitch"]["angle_id"] == "a1"
    assert len(FAKE.calls) == calls_after_pitch


@pytest.mark.asyncio
async def test_force_regenerates_even_when_hash_matches():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    await run_lead_brief(env, biz["id"], force=True)
    assert FAKE.brief_calls == 4


@pytest.mark.asyncio
async def test_changed_input_marks_old_brief_stale_before_regen():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    await run_lead_brief(env, biz["id"], mode="pitch", angle_id="a1")
    seen = {"stale": False}

    async def _check():
        row = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
        seen["stale"] = row["status"] == "stale"

    FAKE.delay_hook = _check
    from sqlalchemy import update
    from neocortex.db.models import Business

    with db.session() as session:
        session.execute(
            update(Business).where(Business.id == biz["id"]).values(name="Acme Plumbing LLC")
        )
    await run_lead_brief(env, biz["id"])
    assert seen["stale"] is True
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"
    assert stored["pitch"] is None


@pytest.mark.asyncio
async def test_two_runs_do_not_leave_a_half_written_brief():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    repo = LeadBriefsRepo(db)
    first = await repo.claim_run(biz["id"])
    assert first
    assert await repo.claim_run(biz["id"]) == ""  # locked while the first run works
    with db.session() as session:  # the first run crashed long ago
        session.execute(
            update(LeadBrief).values(updated_at="2020-01-01T00:00:00+00:00")
        )
    second = await repo.claim_run(biz["id"])
    assert second and second != first
    lost = await repo.save_if_current(
        biz["id"],
        first,
        {"verdict": "skip", "headline": "half", "services": []},
        status="ready",
    )
    assert lost is None
    won = await repo.save_if_current(
        biz["id"],
        second,
        {
            "verdict": "strong",
            "verdict_score": 88,
            "headline": "Complete brief",
            "services": [{"key": "seo", "label": "SEO", "reason": "x", "offered": False}],
            "analysis": {"what_they_do": {"text": "x", "evidence": []}},
        },
        status="ready",
    )
    assert won["headline"] == "Complete brief"
    assert won["verdict"] == "strong"
    assert won["analysis"]["what_they_do"]["text"] == "x"


@pytest.mark.asyncio
async def test_brief_failure_does_not_raise_from_maybe_run():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    FAKE.fail_brief = True
    await maybe_run_lead_brief(env, biz["id"])
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "failed"
    assert "brief model failed" in stored["error"]


@pytest.mark.asyncio
async def test_failed_brief_retries_once_then_waits():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    FAKE.fail_brief = True
    await maybe_run_lead_brief(env, biz["id"])
    first_fail_calls = len(FAKE.calls)
    FAKE.fail_brief = False
    recovered = await run_lead_brief(env, biz["id"])
    assert recovered["brief"]["status"] == "ready"
    retry_calls = len(FAKE.calls)
    assert retry_calls > first_fail_calls

    FAKE.fail_brief = True
    # Force a new failure window by changing the listing name, then fail twice.
    from sqlalchemy import update
    from neocortex.db.models import Business

    with db.session() as session:
        session.execute(
            update(Business).where(Business.id == biz["id"]).values(name="Retry Plumbing")
        )
    await maybe_run_lead_brief(env, biz["id"])
    after_fail = len(FAKE.calls)
    await maybe_run_lead_brief(env, biz["id"])
    after_retry = len(FAKE.calls)
    assert after_retry > after_fail
    skipped = await run_lead_brief(env, biz["id"])
    assert skipped.get("skipped") is True
    assert skipped.get("reason") == "failed_retry_wait"
    assert len(FAKE.calls) == after_retry


@pytest.mark.asyncio
async def test_failed_brief_retries_after_24_hours_or_refresh():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    FAKE.fail_brief = True
    await maybe_run_lead_brief(env, biz["id"])
    await maybe_run_lead_brief(env, biz["id"])
    waiting = await run_lead_brief(env, biz["id"])
    assert waiting.get("reason") == "failed_retry_wait"

    from sqlalchemy import update
    from neocortex.db.models import LeadBrief

    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    with db.session() as session:
        session.execute(
            update(LeadBrief).where(LeadBrief.business_id == biz["id"]).values(updated_at=old)
        )
    FAKE.fail_brief = False
    revived = await run_lead_brief(env, biz["id"])
    assert revived["brief"]["status"] == "ready"

    FAKE.fail_brief = True
    from sqlalchemy import update as update2
    from neocortex.db.models import Business

    with db.session() as session:
        session.execute(
            update2(Business).where(Business.id == biz["id"]).values(name="Refresh Plumbing")
        )
    await maybe_run_lead_brief(env, biz["id"])
    await maybe_run_lead_brief(env, biz["id"])
    FAKE.fail_brief = False
    forced = await run_lead_brief(env, biz["id"], force=True)
    assert forced["brief"]["status"] == "ready"


@pytest.mark.asyncio
async def test_basic_rules_store_skip_brief_without_model_call():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, business_status="CLOSED_PERMANENTLY")
    await BusinessesRepo(db).set_lifecycle_status(biz["id"], "qualified")
    result = await run_lead_brief(env, biz["id"])
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored is not None
    assert stored["status"] == "ready"
    assert stored["verdict"] == "skip"
    assert stored["headline"]
    assert FAKE.calls == []
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "discovered"
    assert result["brief"]["verdict"] == "skip"


@pytest.mark.asyncio
async def test_acted_lead_stays_acted_after_skip_brief():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, business_status="CLOSED_PERMANENTLY")
    await BusinessesRepo(db).set_lifecycle_status(biz["id"], "contacted")
    await run_lead_brief(env, biz["id"])
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "contacted"


@pytest.mark.asyncio
async def test_possible_verdict_does_not_auto_qualify():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    FAKE.verdict = "possible"
    await run_lead_brief(env, biz["id"])
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_no_website_still_gets_a_brief():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, website_url="", seed_research=False)
    result = await run_lead_brief(env, biz["id"])
    assert result["brief"]["status"] == "ready"


@pytest.mark.asyncio
async def test_research_failure_still_runs_brief(monkeypatch):
    from neocortex.scout.research import run_business_research
    import neocortex.scout.research as research_module

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, seed_research=False)

    async def boom(_url):
        raise RuntimeError("down")

    monkeypatch.setattr(research_module, "fetch_website", boom)
    monkeypatch.setattr(research_module, "_analyze_and_enrich", _noop_analyze)
    result = await run_business_research(env, biz["id"], force=True)
    assert result["status"] == "failed"
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored is not None
    assert stored["status"] == "ready"


async def _noop_analyze(*_a, **_k):
    return None


@pytest.mark.asyncio
async def test_analysis_failure_of_brief_does_not_fail_analysis(monkeypatch):
    from neocortex.scout.analysis import run_business_analysis
    import neocortex.scout.analysis as analysis_module

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)

    async def _fit(_env, _payload):
        return {
            "summary": "ok",
            "observations": [],
            "pain_points": [],
            "opportunities": [],
            "icp_fit": {"score": 80, "disqualified": False, "reason": "match"},
        }

    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    FAKE.fail_brief = True
    result = await run_business_analysis(env, biz["id"])
    assert result["ok"] is True
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "failed"


@pytest.mark.asyncio
async def test_failed_brief_lets_old_score_qualify(monkeypatch):
    from neocortex.scout.analysis import run_business_analysis
    import neocortex.scout.analysis as analysis_module

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)

    async def _fit(_env, _payload):
        return {
            "summary": "ok",
            "observations": [],
            "pain_points": [],
            "opportunities": [
                {
                    "service_category": "LEAD_CAPTURE",
                    "title": "Add booking",
                    "description": "Need booking",
                    "evidence": "html",
                    "confidence": 0.9,
                }
            ],
            "icp_fit": {"score": 90, "disqualified": False, "reason": "match"},
        }

    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    FAKE.fail_brief = True
    result = await run_business_analysis(env, biz["id"])
    assert result["ok"] is True
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "failed"
    refreshed = await BusinessesRepo(db).get(biz["id"])
    if result["score"]["overall_score"] >= 60:
        assert refreshed["lifecycle_status"] == "qualified"
    else:
        assert refreshed["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_ready_brief_verdict_beats_later_analysis_score(monkeypatch):
    from neocortex.scout.analysis import run_business_analysis
    import neocortex.scout.analysis as analysis_module

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    FAKE.verdict = "possible"
    await run_lead_brief(env, biz["id"])
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "discovered"

    async def _fit(_env, _payload):
        return {
            "summary": "high score",
            "observations": [],
            "pain_points": [],
            "opportunities": [
                {
                    "service_category": "LEAD_CAPTURE",
                    "title": "Add booking",
                    "description": "Need booking",
                    "evidence": "html",
                    "confidence": 0.9,
                }
            ],
            "icp_fit": {"score": 95, "disqualified": False, "reason": "match"},
        }

    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    calls_before = len(FAKE.calls)
    result = await run_business_analysis(env, biz["id"])
    assert result["ok"] is True
    assert len(FAKE.calls) == calls_before
    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "discovered"


@pytest.mark.asyncio
async def test_research_starts_brief_once(monkeypatch):
    from neocortex.scout.research import run_business_research
    import neocortex.scout.analysis as analysis_module
    import neocortex.scout.research as research_module

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, seed_research=False)

    async def _fetch(_url):
        return {
            "origin": "https://acme.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "url": "https://acme.example",
                    "path": "/",
                    "status": 200,
                    "final_url": "https://acme.example",
                    "content_type": "text/html",
                    "html": "<html><body><h1>Austin plumber</h1><p>Call today.</p></body></html>",
                    "error": "",
                }
            ],
            "robots_txt": "",
        }

    async def _fit(_env, _payload):
        return {
            "summary": "ok",
            "observations": [],
            "pain_points": [],
            "opportunities": [],
            "icp_fit": {"score": 80, "disqualified": False, "reason": "match"},
        }

    async def _noop_enrich(*_a, **_k):
        return {"ok": True}

    monkeypatch.setattr(research_module, "fetch_website", _fetch)
    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    monkeypatch.setattr(
        "neocortex.scout.enrichment_service.run_business_enrichment", _noop_enrich
    )
    result = await run_business_research(env, biz["id"], force=True)
    assert result["status"] == "completed"
    assert FAKE.brief_calls == 2
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"


@pytest.mark.asyncio
async def test_get_and_post_brief_routes():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await _biz(db)

    missing = await handle(
        _FakeRequest(headers=_auth(env)), env, f"/api/businesses/{biz['id']}/brief", "GET"
    )
    assert json.loads(missing.body) == {"ok": True, "brief": None}

    posted = await handle(
        _FakeRequest(body={"force": True}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/brief",
        "POST",
    )
    assert posted.status == 202
    body = json.loads(posted.body)
    assert body["job"]["type"] == "lead_brief"
    assert env.LEAD_BRIEF.last_params["params"]["mode"] == "brief"
    assert env.LEAD_BRIEF.last_params["params"]["force"] is True
    assert env.LEAD_BRIEF.last_params["params"]["business_id"] == biz["id"]

    await run_lead_brief(env, biz["id"])
    got = await handle(
        _FakeRequest(headers=_auth(env)), env, f"/api/businesses/{biz['id']}/brief", "GET"
    )
    payload = json.loads(got.body)
    assert payload["ok"] is True
    assert payload["brief"]["verdict"] == "strong"
    assert payload["brief"]["analysis"]["what_they_do"]["text"]
    assert payload["brief"]["angles"][0]["cost"]


@pytest.mark.asyncio
async def test_repeated_brief_and_pitch_clicks_return_active_job():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    biz = await _biz(Database(env.DB))
    first = await handle(
        _FakeRequest(body={}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/brief",
        "POST",
    )
    second = await handle(
        _FakeRequest(body={}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/brief",
        "POST",
    )
    assert first.status == 202
    assert second.status == 202
    first_job = json.loads(first.body)["job"]["id"]
    second_body = json.loads(second.body)
    assert second_body["job"]["id"] == first_job
    assert env.LEAD_BRIEF.creates == 1

    blocked = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert blocked.status == 409
    assert env.LEAD_BRIEF.creates == 1

    await run_lead_brief(env, biz["id"])
    await JobsRepo(Database(env.DB)).update_status(first_job, "completed")
    pitch_a = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    pitch_b = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert json.loads(pitch_a.body)["job"]["id"] == json.loads(pitch_b.body)["job"]["id"]
    assert env.LEAD_BRIEF.creates == 2


@pytest.mark.asyncio
async def test_post_pitch_starts_workflow():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    biz = await _biz(Database(env.DB))
    posted = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert posted.status == 202
    assert json.loads(posted.body)["job"]["type"] == "lead_pitch"
    assert env.LEAD_BRIEF.last_params["params"]["mode"] == "pitch"
    assert env.LEAD_BRIEF.last_params["params"]["angle_id"] == "a1"


@pytest.mark.asyncio
async def test_pitch_writes_onto_ready_brief():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    result = await run_lead_brief(env, biz["id"], mode="pitch", angle_id="a1")
    assert result["brief"]["pitch"]["angle_id"] == "a1"
    assert any(call["task"] == "pitch" for call in FAKE.calls)


@pytest.mark.asyncio
async def test_list_includes_brief_score_and_email_fields():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await LeadScoresRepo(db).upsert(
        biz["id"],
        overall_score=71,
        fit_score=70,
        need_score=70,
        timing_score=70,
        contactability_score=70,
        service_fit_score=70,
        confidence_score=70,
        explanation=[{"label": "Phone available", "delta": 12}],
    )
    await run_lead_brief(env, biz["id"])
    listed = await BusinessesRepo(db).list()
    item = listed["items"][0]
    assert item["verdict"] == "strong"
    assert item["headline"]
    assert item["services"]
    assert item["overall_score"] == 71
    assert item["score_explanation"][0]["label"] == "Phone available"
    assert item["has_email"] is True


@pytest.mark.asyncio
async def test_list_filters_and_unknown_values():
    env = _FakeEnv()
    db = Database(env.DB)
    strong = await _biz(db, name="Strong Co", review_count=80, rating=4.8, photo_count=4)
    unknown = await BusinessesRepo(db).create(name="Unknown Co", review_count=0, rating=0, photo_count=0)
    await run_lead_brief(env, strong["id"])
    repo = BusinessesRepo(db)

    by_verdict = await repo.list(verdict="strong")
    assert [i["id"] for i in by_verdict["items"]] == [strong["id"]]

    stored = await LeadBriefsRepo(db).get_by_business_id(strong["id"])
    service_key = stored["services"][0]["key"]
    by_service = await repo.list(service=service_key)
    assert [i["id"] for i in by_service["items"]] == [strong["id"]]

    reviews = await repo.list(reviews_min=50)
    assert unknown["id"] not in {i["id"] for i in reviews["items"]}
    assert strong["id"] in {i["id"] for i in reviews["items"]}

    rating = await repo.list(rating_min=4)
    assert unknown["id"] not in {i["id"] for i in rating["items"]}

    photos = await repo.list(photos_min=1)
    assert unknown["id"] not in {i["id"] for i in photos["items"]}

    claimed = await repo.list(claimed=True)
    assert unknown["id"] not in {i["id"] for i in claimed["items"]}
    assert strong["id"] in {i["id"] for i in claimed["items"]}

    unclaimed = await repo.list(claimed=False)
    assert unknown["id"] not in {i["id"] for i in unclaimed["items"]}
    assert strong["id"] not in {i["id"] for i in unclaimed["items"]}

    no_site = await repo.list(has_website=False)
    assert unknown["id"] in {i["id"] for i in no_site["items"]}

    no_phone = await repo.list(has_phone=False)
    assert unknown["id"] in {i["id"] for i in no_phone["items"]}
    assert strong["id"] not in {i["id"] for i in no_phone["items"]}

    with_email = await repo.list(has_email=True)
    assert strong["id"] in {i["id"] for i in with_email["items"]}
    without_email = await repo.list(has_email=False)
    assert unknown["id"] in {i["id"] for i in without_email["items"]}
    assert strong["id"] not in {i["id"] for i in without_email["items"]}

    await LeadScoresRepo(db).upsert(
        strong["id"],
        overall_score=71,
        fit_score=70,
        need_score=70,
        timing_score=70,
        contactability_score=70,
        service_fit_score=70,
        confidence_score=70,
        explanation=[],
    )
    high_score = await repo.list(score_min=70)
    assert [i["id"] for i in high_score["items"]] == [strong["id"]]
    low_score = await repo.list(score_max=50)
    assert strong["id"] not in {i["id"] for i in low_score["items"]}


@pytest.mark.asyncio
async def test_list_route_rejects_invalid_filters():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(url="https://x.test/api/businesses?verdict=maybe", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    assert response.status == 400
    bad_bool = await handle(
        _FakeRequest(url="https://x.test/api/businesses?has_email=yes", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    assert bad_bool.status == 400
    bad_reviews = await handle(
        _FakeRequest(url="https://x.test/api/businesses?reviews_min=abc", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    assert bad_reviews.status == 400
    bad_service = await handle(
        _FakeRequest(url="https://x.test/api/businesses?service=not_a_service", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    assert bad_service.status == 400
    voice = await handle(
        _FakeRequest(url="https://x.test/api/businesses?service=voice_agent", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    assert voice.status == 200


@pytest.mark.asyncio
async def test_demo_user_cannot_start_brief_or_pitch():
    from neocortex.auth.password import hash_password
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.repos.sessions import SessionsRepo
    from neocortex.db.repos.users import UsersRepo

    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    await UsersRepo(db).create(
        id="demo1",
        email="demo@example.com",
        name="Demo",
        password_hash=await hash_password("x"),
        role="demo",
    )
    await SessionsRepo(db).create(user_id="demo1", token="demo-sess", expires_at=new_expiry())
    biz = await _biz(db)
    from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
    from neocortex.db.repos.campaigns import CampaignsRepo

    camp = await CampaignsRepo(db).create(
        name="Demo camp",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="demo1",
    )
    await CampaignLeadsRepo(db).attach(campaign_id=camp["id"], business_id=biz["id"])
    headers = {"cookie": "session=demo-sess"}
    brief = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/brief",
        "POST",
    )
    pitch = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert brief.status == 403
    assert pitch.status == 403
    assert env.LEAD_BRIEF.last_params is None
    readable = await handle(
        _FakeRequest(headers=headers), env, f"/api/businesses/{biz['id']}/brief", "GET"
    )
    assert readable.status == 200


@pytest.mark.asyncio
async def test_demo_research_may_auto_brief_own_lead(monkeypatch):
    """Demo users still cannot press brief or pitch. Research of their own lead
    may write the automatic brief; that spend is allowed."""
    from neocortex.auth.password import hash_password
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
    from neocortex.db.repos.campaigns import CampaignsRepo
    from neocortex.db.repos.sessions import SessionsRepo
    from neocortex.db.repos.users import UsersRepo
    from neocortex.scout.research import run_business_research
    import neocortex.scout.analysis as analysis_module
    import neocortex.scout.research as research_module

    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    await UsersRepo(db).create(
        id="demo1",
        email="demo@example.com",
        name="Demo",
        password_hash=await hash_password("x"),
        role="demo",
    )
    await SessionsRepo(db).create(user_id="demo1", token="demo-sess", expires_at=new_expiry())
    biz = await _biz(db, seed_research=False)
    camp = await CampaignsRepo(db).create(
        name="Demo camp",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="demo1",
    )
    await CampaignLeadsRepo(db).attach(campaign_id=camp["id"], business_id=biz["id"])
    headers = {"cookie": "session=demo-sess"}

    research = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/research",
        "POST",
    )
    analyze = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/analyze",
        "POST",
    )
    assert research.status == 202
    assert analyze.status == 202

    async def _fetch(_url):
        return {
            "origin": "https://acme.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "url": "https://acme.example",
                    "path": "/",
                    "status": 200,
                    "final_url": "https://acme.example",
                    "content_type": "text/html",
                    "html": "<html><body><h1>Austin plumber</h1><p>Call today.</p></body></html>",
                    "error": "",
                }
            ],
            "robots_txt": "",
        }

    async def _fit(_env, _payload):
        return {
            "summary": "ok",
            "observations": [],
            "pain_points": [],
            "opportunities": [],
            "icp_fit": {"score": 80, "disqualified": False, "reason": "match"},
        }

    async def _noop_enrich(*_a, **_k):
        return {"ok": True}

    monkeypatch.setattr(research_module, "fetch_website", _fetch)
    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    monkeypatch.setattr(
        "neocortex.scout.enrichment_service.run_business_enrichment", _noop_enrich
    )
    await run_business_research(env, biz["id"], force=True)
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored is not None
    assert stored["status"] == "ready"
    assert FAKE.brief_calls == 2

    brief = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/brief",
        "POST",
    )
    pitch = await handle(
        _FakeRequest(body={"angle_id": "a1"}, headers=headers),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert brief.status == 403
    assert pitch.status == 403
    readable = await handle(
        _FakeRequest(headers=headers), env, f"/api/businesses/{biz['id']}/brief", "GET"
    )
    assert readable.status == 200
    assert json.loads(readable.body)["brief"]["status"] == "ready"


@pytest.mark.asyncio
async def test_research_without_website_still_attempts_brief():
    from neocortex.scout.research import run_business_research

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db, website_url="", seed_research=False)
    with pytest.raises(ValueError, match="no website"):
        await run_business_research(env, biz["id"])
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"


@pytest.mark.asyncio
async def test_list_route_applies_verdict_filter():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    strong = await _biz(db, name="Strong Co")
    other = await _biz(db, name="Other Co")
    await run_lead_brief(env, strong["id"])
    FAKE.verdict = "skip"
    await run_lead_brief(env, other["id"])
    response = await handle(
        _FakeRequest(
            url="https://x.test/api/businesses?verdict=strong", headers=_auth(env)
        ),
        env,
        "/api/businesses",
        "GET",
    )
    assert response.status == 200
    payload = json.loads(response.body)
    assert [item["id"] for item in payload["items"]] == [strong["id"]]
    assert payload["items"][0]["verdict"] == "strong"


@pytest.mark.asyncio
async def test_pitch_without_angle_id_is_rejected():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    biz = await _biz(Database(env.DB))
    posted = await handle(
        _FakeRequest(body={}, headers=_auth(env)),
        env,
        f"/api/businesses/{biz['id']}/pitch",
        "POST",
    )
    assert posted.status == 400
    assert env.LEAD_BRIEF.last_params is None


@pytest.mark.asyncio
async def test_end_to_end_research_brief_get_list_pitch_then_unchanged(monkeypatch):
    from neocortex.scout.research import run_business_research
    import neocortex.scout.analysis as analysis_module
    import neocortex.scout.research as research_module

    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await _biz(db, seed_research=False)

    async def _fetch(_url):
        return {
            "origin": "https://acme.example",
            "ssl_enabled": True,
            "pages": [
                {
                    "url": "https://acme.example",
                    "path": "/",
                    "status": 200,
                    "final_url": "https://acme.example",
                    "content_type": "text/html",
                    "html": "<html><body><h1>Austin plumber</h1><p>Call today. Family plumbing.</p></body></html>",
                    "error": "",
                }
            ],
            "robots_txt": "",
        }

    async def _fit(_env, _payload):
        return {
            "summary": "ok",
            "observations": [],
            "pain_points": [],
            "opportunities": [],
            "icp_fit": {"score": 80, "disqualified": False, "reason": "match"},
        }

    async def _noop_enrich(*_a, **_k):
        return {"ok": True}

    monkeypatch.setattr(research_module, "fetch_website", _fetch)
    monkeypatch.setattr(analysis_module, "analyze_website", _fit)
    monkeypatch.setattr(
        "neocortex.scout.enrichment_service.run_business_enrichment", _noop_enrich
    )

    researched = await run_business_research(env, biz["id"], force=True)
    assert researched["status"] == "completed"
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready"
    first_calls = list(FAKE.calls)
    assert [c["task"] for c in first_calls if c["task"] in {"lead_brief", "fact_check"}] == [
        "lead_brief",
        "fact_check",
    ]

    got = await handle(
        _FakeRequest(headers=_auth(env)), env, f"/api/businesses/{biz['id']}/brief", "GET"
    )
    brief = json.loads(got.body)["brief"]
    assert brief["analysis"]["what_they_do"]["text"]
    assert brief["angles"][0]["cost"]

    listed = await handle(
        _FakeRequest(url="https://x.test/api/businesses", headers=_auth(env)),
        env,
        "/api/businesses",
        "GET",
    )
    items = json.loads(listed.body)["items"]
    match = next(item for item in items if item["id"] == biz["id"])
    assert match["verdict"] == brief["verdict"]

    pitched = await run_lead_brief(env, biz["id"], mode="pitch", angle_id=brief["angles"][0]["id"])
    assert pitched["brief"]["pitch"]
    calls_after_pitch = len(FAKE.calls)

    second = await run_business_research(env, biz["id"], force=False)
    assert second.get("skipped") is True or second.get("status") == "completed"
    again = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert again["pitch"]
    assert len(FAKE.calls) == calls_after_pitch


@pytest.mark.asyncio
async def test_overlapping_runs_pay_once_and_keep_the_brief_ready():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    results = await asyncio.gather(
        run_lead_brief(env, biz["id"]), run_lead_brief(env, biz["id"])
    )
    assert FAKE.brief_calls == 2  # one brief and its check, not two of each
    assert sorted(bool(r.get("skipped")) for r in results) == [False, True]
    assert (await LeadBriefsRepo(db).get_by_business_id(biz["id"]))["status"] == "ready"


@pytest.mark.asyncio
async def test_refresh_during_a_pitch_does_not_lose_the_pitch_or_go_stale():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    token = await LeadBriefsRepo(db).claim_run(biz["id"])  # a pitch is being written
    refreshed = await run_lead_brief(env, biz["id"], force=True)
    assert refreshed["reason"] == "in_progress"
    await LeadBriefsRepo(db).release_run(biz["id"], token)
    await run_lead_brief(env, biz["id"], mode="pitch", angle_id="a1")
    calls = len(FAKE.calls)
    await maybe_run_lead_brief(env, biz["id"])
    assert len(FAKE.calls) == calls
    stored = await LeadBriefsRepo(db).get_by_business_id(biz["id"])
    assert stored["status"] == "ready" and stored["pitch"]


@pytest.mark.asyncio
async def test_failed_pitch_frees_the_lead():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    with pytest.raises(ValueError):
        await run_lead_brief(env, biz["id"], mode="pitch", angle_id="nope")
    assert await LeadBriefsRepo(db).claim_run(biz["id"])


@pytest.mark.asyncio
async def test_failed_refresh_is_not_listed_as_a_strong_lead():
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    await run_lead_brief(env, biz["id"])
    assert (await BusinessesRepo(db).list(verdict="strong"))["total"] == 1
    FAKE.fail_brief = True
    with pytest.raises(ValueError):
        await run_lead_brief(env, biz["id"], force=True)
    assert (await BusinessesRepo(db).list(verdict="strong"))["total"] == 0
    assert (await BusinessesRepo(db).list())["items"][0]["verdict"] == ""


@pytest.mark.parametrize("reply", ["{}", '{"verdict": "strong"}', '{"qualification": {"fit": {}}}'])
def test_incomplete_model_answer_is_an_error(reply):
    from neocortex.scout.lead_brief import _parse_brief_payload

    with pytest.raises(ValueError, match="incomplete"):
        _parse_brief_payload(reply)


@pytest.mark.asyncio
async def test_campaign_without_a_profile_uses_the_one_that_lists_services():
    from neocortex.db.repos.campaigns import CampaignsRepo
    from neocortex.db.repos.profiles import ProfilesRepo
    from neocortex.scout.brief_runner import _seller_context

    env = _FakeEnv()
    db = Database(env.DB)
    biz = await _biz(db)
    assert (await _seller_context(db, biz["id"]))[1] is None
    await ProfilesRepo(db).create(name="Empty profile")
    seller = await ProfilesRepo(db).create(name="Seller", services=[{"name": "Online booking"}])
    assert (await _seller_context(db, biz["id"]))[1]["id"] == seller["id"]
    await ProfilesRepo(db).create(name="Other", services=[{"name": "SEO"}])
    assert (await _seller_context(db, biz["id"]))[1] is None  # two sellers: do not guess
