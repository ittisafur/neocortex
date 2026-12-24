"""Tests for lead brief facts, rules, generation and pitch."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from neocortex.llm.types import ProviderPlan, Tier
from neocortex.scout.lead_brief import (
    brief_input_hash,
    build_facts,
    generate_brief,
    generate_pitch,
    parse_model_json,
    passes_basic_rules,
    suggest_services,
)
from neocortex.scout.lead_brief_prompts import BANNED_PHRASES
from neocortex.scout.lead_brief_prompts import brief_system, pitch_system

_PLAN = ProviderPlan(
    tier=Tier.CHEAP, provider="openrouter", model="test/brief-model", daily_cap_credits=1.0
)
_CHECK_PLAN = ProviderPlan(
    tier=Tier.CHEAP, provider="openrouter", model="test/check-model", daily_cap_credits=1.0
)
_PITCH_PLAN = ProviderPlan(
    tier=Tier.CHEAP, provider="openrouter", model="test/pitch-model", daily_cap_credits=1.0
)

SECRET_EMAIL = "owner.secret@acme-plumbing.test"
SECRET_PHONE = "+15125550999"


def _business(**overrides):
    row = {
        "id": "biz_1",
        "name": "Acme Plumbing",
        "industry": "plumbing",
        "city": "Austin",
        "state": "TX",
        "country": "US",
        "website_url": "https://acme.example",
        "phone": "512-555-0100",
        "review_count": 86,
        "rating": 4.6,
        "photo_count": 12,
        "employee_count": 0,
        "business_status": "OPERATIONAL",
        "gbp_claim_status": "claimed",
        "description": "Family plumbing in Austin",
    }
    row.update(overrides)
    return row


def _research(**overrides):
    signals = {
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
        "contact_hits": [{"kind": "email", "value": SECRET_EMAIL, "source_path": "/"}],
    }
    row = {
        "research_status": "completed",
        "website_status": "ok",
        "website_title": "Acme Plumbing Austin",
        "ssl_enabled": 1,
        "has_contact_form": 0,
        "has_booking": 0,
        "has_chat": 0,
        "signals_json": json.dumps(signals),
        "research_summary": "Title: Acme",
    }
    row.update(overrides)
    return row


def _contacts():
    return [
        {
            "full_name": "Pat Owner",
            "first_name": "Pat",
            "title": "Owner",
            "email": SECRET_EMAIL,
            "phone": SECRET_PHONE,
            "is_primary": 1,
        }
    ]


def _profile(**overrides):
    row = {
        "name": "Itti",
        "kind": "freelancer",
        "services": ["Website builds", "Online booking setup", "SEO"],
        "pricing": "Projects start at a fixed quote.",
        "prohibited_claims": "Never promise page-one rankings.",
        "benefits": "Plain sites that take bookings.",
    }
    row.update(overrides)
    return row


def _icp(**overrides):
    row = {
        "target_industries": ["plumbing"],
        "geographies": [{"city": "Austin", "state": "TX"}],
        "disqualifiers": ["franchise", "already has online booking"],
        "company_size_signals": ["under 500 Google reviews"],
    }
    row.update(overrides)
    return row


def _supported_brief_json(**overrides):
    payload = {
        "verdict": "strong",
        "verdict_score": 82,
        "headline": "Acme Plumbing takes work by phone, 86 reviews",
        "analysis": {
            "what_they_do": {
                "text": "Acme Plumbing is a plumbing business in Austin, TX, US.",
                "evidence": ["listing.name", "listing.industry", "listing.location"],
            },
            "who_they_serve": {
                "text": "The listing describes family plumbing in Austin.",
                "evidence": ["listing.description", "listing.location"],
            },
            "how_customers_reach_them": {
                "text": "A phone is on the listing. I didn't see a way to book online.",
                "evidence": ["listing.phone_present", "site.booking"],
            },
            "working": [
                {
                    "text": "The listing shows 86 Google reviews.",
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
                "rating": "good",
                "reason": "The listing industry is plumbing in Austin, TX, US.",
                "evidence": ["listing.industry", "listing.location"],
            },
            "need": {
                "rating": "good",
                "reason": "I didn't see a way to book online.",
                "evidence": ["site.booking"],
            },
            "ability_to_pay": {
                "rating": "mixed",
                "reason": "I infer they can pay from 86 Google reviews; staff count is unknown.",
                "evidence": ["listing.reviews", "listing.staff"],
            },
            "reachable": {
                "rating": "good",
                "reason": "A contact first name Pat with title Owner is on file, and a phone is on the listing.",
                "evidence": ["contact.first_name", "contact.title", "listing.phone_present"],
            },
            "timing": {
                "rating": "mixed",
                "reason": "They already have 86 Google reviews, so the listing is active.",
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
            }
        ],
        "angles": [
            {
                "id": "a1",
                "title": "Phone-only booking",
                "hook": "I didn't see a way to book online, so jobs wait on the phone.",
                "cost": "someone who wants a time still has to call or wait for a reply",
                "why_now": "The listing already shows 86 Google reviews.",
                "service_key": "booking",
                "evidence": ["site.booking", "listing.reviews"],
                "avoid": "Do not say they miss calls.",
            },
            {
                "id": "a2",
                "title": "No form",
                "hook": "I didn't see a form, so a visitor cannot leave a job request.",
                "cost": "someone who will not call has no written way to ask for a visit",
                "why_now": "",
                "service_key": "lead_capture",
                "evidence": ["site.form", "listing.phone_present"],
                "avoid": "Do not claim the form is broken.",
            },
        ],
    }
    payload.update(overrides)
    return payload


def _all_supported(claims):
    return {"claims": [{"id": c["id"], "why": "cited", "verdict": "ok"} for c in claims]}


class FakeComplete:
    def __init__(self, brief=None, check=None, pitch=None, brief_texts=None):
        self.brief = brief if brief is not None else _supported_brief_json()
        self.check = check
        self.pitch = pitch
        self.brief_texts = list(brief_texts or [])
        self.calls: list[dict] = []

    async def __call__(
        self,
        env,
        *,
        task,
        messages,
        max_tokens=2048,
        operation=None,
        credits=1.0,
        json_schema=None,
        reasoning=None,
        **kwargs,
    ):
        self.calls.append(
            {
                "task": task,
                "messages": messages,
                "operation": operation,
                "max_tokens": max_tokens,
                "json_schema": json_schema,
                "reasoning": reasoning,
            }
        )
        if task == "lead_brief":
            if self.brief_texts:
                text = self.brief_texts.pop(0)
            else:
                text = json.dumps(self.brief)
            return text, _PLAN
        if task == "fact_check":
            user = json.loads(messages[-1]["content"])
            payload = self.check if self.check is not None else _all_supported(user.get("claims") or [])
            return json.dumps(payload), _CHECK_PLAN
        if task == "pitch":
            payload = self.pitch or {
                "call_opener": "Pat, I didn't see a way to book online, only the phone. Worth a short look?",
                "email_subject": "Booking on the Acme site",
                "email_body": "Pat, I didn't see a way to book online. If evening calls wait until morning, a booking page would take that job. Open to a two-minute look?",
                "follow_up": "One more fact: the listing already shows 86 Google reviews, so people are finding you.",
                "objections": [
                    {
                        "objection": "We get enough work from calls.",
                        "answer": "Then this is only useful if some callers hang up when nobody answers.",
                    },
                    {
                        "objection": "We already have a website.",
                        "answer": "The site is there. I didn't see a way to book online.",
                    },
                ],
                "next_step": "Reply with a time that is easy this week.",
            }
            return json.dumps(payload), _PITCH_PLAN
        raise AssertionError(f"unexpected task {task}")


def _prompt_blob(fake: FakeComplete) -> str:
    parts = []
    for call in fake.calls:
        for message in call["messages"]:
            parts.append(str(message.get("content") or ""))
    return "\n".join(parts)


# --- facts -----------------------------------------------------------------


def test_build_facts_labels_listing_and_unknowns():
    facts = build_facts(_business(), _research(), _contacts(), {"enrich_status": "completed", "contacts_found": 1})
    assert facts["listing.name"]["value"] == "Acme Plumbing"
    assert facts["listing.reviews"]["value"] == "86"
    assert facts["unknown.years"]["value"] == "unknown"
    assert facts["unknown.ads"]["value"] == "unknown"
    assert facts["contact.first_name"]["value"] == "Pat"
    assert facts["contact.title"]["value"] == "Owner"
    assert facts["contact.has_email"]["value"] == "yes"
    blob = json.dumps(facts)
    assert SECRET_EMAIL not in blob
    assert SECRET_PHONE not in blob
    assert "512-555-0100" not in blob


def test_unknown_review_count_is_unknown_not_zero():
    facts = build_facts(_business(review_count=0, rating=0, photo_count=0), _research(), [], None)
    assert facts["listing.reviews"]["value"] == "unknown"
    assert facts["listing.rating"]["value"] == "unknown"


def test_absent_booking_says_did_not_see_never_lack():
    facts = build_facts(_business(), _research(), _contacts(), None)
    value = facts["site.booking"]["value"]
    assert "I didn't see" in value
    assert "lack" not in value.lower()
    assert "missed call" in facts["site.phone_cta"]["value"]


def test_unread_site_marks_read_unread_and_omits_site_gaps():
    facts = build_facts(
        _business(),
        {"research_status": "failed", "research_summary": "timeout"},
        _contacts(),
        None,
    )
    assert facts["site.read"]["value"].startswith("unread")
    assert "site.booking" not in facts
    assert "site.form" not in facts


def test_no_website_still_builds_listing_facts():
    facts = build_facts(_business(website_url=""), None, _contacts(), None)
    assert facts["listing.website"]["value"] == "none on listing"
    assert facts["site.read"]["value"] == "no website on listing"
    assert "site.booking" not in facts


# --- basic rules -----------------------------------------------------------


@pytest.mark.parametrize("reviews", [1, 12, 24, 49, 5000])
def test_review_count_never_rules_a_lead_out(reviews):
    biz = _business(review_count=reviews)
    facts = build_facts(biz, _research(), _contacts(), None)
    assert passes_basic_rules(biz, facts, _contacts()) == (True, "")


def test_unknown_review_count_passes_basic_rules():
    biz = _business(review_count=0)
    facts = build_facts(biz, _research(), _contacts(), None)
    ok, _ = passes_basic_rules(biz, facts, _contacts())
    assert ok is True


def test_no_upper_review_limit():
    biz = _business(review_count=5000)
    facts = build_facts(biz, _research(), _contacts(), None)
    ok, _ = passes_basic_rules(biz, facts, _contacts())
    assert ok is True


def test_permanently_closed_fails():
    biz = _business(business_status="CLOSED_PERMANENTLY")
    facts = build_facts(biz, _research(), _contacts(), None)
    ok, reason = passes_basic_rules(biz, facts, _contacts())
    assert ok is False
    assert "closed" in reason.lower()


def test_no_phone_email_or_website_fails():
    biz = _business(website_url="", phone="")
    facts = build_facts(biz, None, [], None)
    ok, reason = passes_basic_rules(biz, facts, [])
    assert ok is False
    assert "phone" in reason.lower()


# --- services --------------------------------------------------------------


def test_suggest_services_cites_facts_and_ranks_offered_first():
    facts = build_facts(_business(), _research(), _contacts(), None)
    profile = _profile(services=["SEO help", "Online booking setup"])
    rows = suggest_services(facts, profile)
    assert rows
    assert all(row["evidence"] for row in rows)
    assert all(fid in facts for row in rows for fid in row["evidence"])
    offered = [row for row in rows if row["offered"]]
    assert offered
    assert rows[0]["offered"] is True
    booking = next(row for row in rows if row["key"] == "booking")
    assert booking["offered"] is True
    assert "booking" in booking["profile_service"].lower()
    assert "I didn't see" in booking["reason"]


def test_suggest_services_matches_non_english_profile_text():
    facts = build_facts(_business(website_url=""), None, _contacts(), None)
    rows = suggest_services(facts, _profile(services=["diseño de sitio web"]))
    website = next(row for row in rows if row["key"] == "website")
    assert website["offered"] is True
    assert website["profile_service"] == "diseño de sitio web"


def test_unread_site_does_not_invent_booking_gap_service():
    facts = build_facts(_business(), {"research_status": "failed"}, _contacts(), None)
    keys = {row["key"] for row in suggest_services(facts, _profile())}
    assert "booking" not in keys
    assert "lead_capture" not in keys
    assert "website" not in keys


# --- hash ------------------------------------------------------------------


def test_brief_input_hash_is_stable_and_changes_with_input():
    args = dict(
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    first = brief_input_hash(**args)
    second = brief_input_hash(**args)
    assert first == second
    changed = dict(args)
    changed["business"] = _business(review_count=90)
    assert brief_input_hash(**changed) != first
    stamped = dict(args)
    stamped["business"] = _business(
        lifecycle_status="qualified", updated_at="2026-06-01T00:00:00+00:00"
    )
    assert brief_input_hash(**stamped) == first
    summarised = dict(args)
    summarised["research"] = _research(
        research_summary="rewritten after analysis", conversion_score=99
    )
    assert brief_input_hash(**summarised) == first


# --- prompts ---------------------------------------------------------------


def test_brief_prompt_asks_founder_questions_and_has_examples():
    system = brief_system(_profile())
    for needle in (
        "kind of customer",
        "problem I can prove",
        "can they pay",
        "years, reviews, locations, staff, financing",
        "person who decides",
        "why now",
        "walk away",
        "GOOD angle",
        "BAD angle",
        "Never promise page-one rankings.",
        "Projects start at a fixed quote.",
        '"I"',
    ):
        assert needle in system
    agency = brief_system(_profile(kind="agency", name="Shop Co"))
    assert '"we"' in agency


def test_pitch_prompt_has_limits_and_examples():
    system = pitch_system(_profile())
    assert "under 35 words" in system
    assert "under 90 words" in system
    assert "GOOD opener" in system
    assert "BAD opener" in system


# --- generate_brief --------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_brief_calls_lead_brief_then_fact_check(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    tasks = [c["task"] for c in fake.calls]
    assert tasks[0] == "lead_brief"
    assert "fact_check" in tasks
    assert brief["verdict"] == "strong"
    assert brief["models"]["brief"] == "test/brief-model"
    assert brief["models"]["check"] == "test/check-model"
    assert brief["pitch"] is None
    assert brief["facts"]["listing.reviews"]["value"] == "86"
    assert 2 <= len(brief["qualification"]["questions"]) <= 4
    assert brief["angles"]
    blob = _prompt_blob(fake)
    assert SECRET_EMAIL not in blob
    assert SECRET_PHONE not in blob
    assert "512-555-0100" not in blob
    assert "Pat" in blob


@pytest.mark.asyncio
async def test_basic_rule_failure_skips_without_model_call(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(business_status="CLOSED_PERMANENTLY"),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert fake.calls == []
    assert brief["verdict"] == "skip"
    assert brief["angles"] == []


@pytest.mark.asyncio
async def test_bad_json_gets_one_repair_attempt(monkeypatch):
    fake = FakeComplete(brief_texts=["not json at all", json.dumps(_supported_brief_json())])
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    brief_calls = [c for c in fake.calls if c["task"] == "lead_brief"]
    assert len(brief_calls) == 2
    assert brief_calls[1]["operation"] == "lead_brief_repair"
    assert brief["verdict"] in {"strong", "possible", "skip"}


@pytest.mark.asyncio
async def test_unparseable_json_after_repair_raises(monkeypatch):
    fake = FakeComplete(brief_texts=["nope", "still nope"])
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    with pytest.raises(ValueError):
        await generate_brief(
            SimpleNamespace(),
            business=_business(),
            research=_research(),
            contacts=_contacts(),
            enrichment=None,
            profile=_profile(),
            icp=_icp(),
        )


@pytest.mark.asyncio
async def test_claim_without_evidence_is_dropped(monkeypatch):
    payload = _supported_brief_json()
    payload["analysis"]["working"] = [{"text": "They are the best plumber in Texas.", "evidence": []}]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    texts = [c["text"] for c in brief["analysis"]["working"]]
    assert "They are the best plumber in Texas." not in texts


@pytest.mark.asyncio
async def test_invented_number_is_dropped_even_without_fact_check_help(monkeypatch):
    payload = _supported_brief_json()
    payload["analysis"]["working"] = [
        {"text": "They lose 40 jobs a week.", "evidence": ["listing.reviews"]}
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    texts = " ".join(c["text"] for c in brief["analysis"]["working"])
    assert "40" not in texts


@pytest.mark.asyncio
async def test_fact_check_drops_unsupported_claim_without_numbers(monkeypatch):
    payload = _supported_brief_json()
    payload["analysis"]["working"] = [
        {"text": "The owner clearly cares about every customer.", "evidence": ["listing.name"]}
    ]

    def check_payload(claims):
        return {"claims": [{"id": claim["id"], "why": "judged", "verdict": "ok" if "cares about every customer" not in claim["text"] else "wrong"} for claim in claims]}

    fake = FakeComplete(brief=payload)
    original = fake.__call__

    async def wrapped(
        env,
        *,
        task,
        messages,
        max_tokens=2048,
        operation=None,
        credits=1.0,
        json_schema=None,
        reasoning=None,
        **kwargs,
    ):
        if task == "fact_check":
            fake.calls.append(
                {
                    "task": task,
                    "messages": messages,
                    "operation": operation,
                    "max_tokens": max_tokens,
                    "json_schema": json_schema,
                    "reasoning": reasoning,
                }
            )
            user = json.loads(messages[-1]["content"])
            return json.dumps(check_payload(user.get("claims") or [])), _CHECK_PLAN
        return await original(
            env,
            task=task,
            messages=messages,
            max_tokens=max_tokens,
            operation=operation,
            credits=credits,
            json_schema=json_schema,
            reasoning=reasoning,
        )

    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", wrapped)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    texts = " ".join(c["text"] for c in brief["analysis"]["working"])
    assert "cares about every customer" not in texts


@pytest.mark.asyncio
async def test_check_without_valid_evidence_becomes_unknown(monkeypatch):
    payload = _supported_brief_json()
    payload["qualification"]["fit"] = {
        "rating": "good",
        "reason": "Perfect match.",
        "evidence": ["does.not.exist"],
    }
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["qualification"]["fit"]["rating"] == "unknown"
    assert brief["verdict"] != "strong"


@pytest.mark.asyncio
async def test_poor_need_is_a_skip_whatever_the_model_says(monkeypatch):
    payload = _supported_brief_json()
    payload["qualification"]["need"] = {
        "rating": "poor",
        "reason": "I didn't see a way to book online.",
        "evidence": ["site.booking"],
    }
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["verdict"] == "skip"


@pytest.mark.asyncio
async def test_outside_texas_does_not_skip_a_texas_listing(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(disqualifiers=["outside Texas"]),
    )
    assert brief["verdict"] != "skip"


@pytest.mark.asyncio
async def test_outside_named_place_disqualifier_skips(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(disqualifiers=["outside Dallas"]),
    )
    assert brief["verdict"] == "skip"
    assert brief["angles"] == []


@pytest.mark.asyncio
async def test_icp_disqualifier_backed_by_fact_skips_and_clears_angles(monkeypatch):
    research = _research()
    signals = json.loads(research["signals_json"])
    signals["has_booking"] = True
    research["signals_json"] = json.dumps(signals)
    research["has_booking"] = 1
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=research,
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["verdict"] == "skip"
    assert brief["angles"] == []


@pytest.mark.asyncio
async def test_unread_site_gaps_are_unknown_never_missing(monkeypatch):
    payload = _supported_brief_json()
    payload["analysis"]["missing"] = [
        {"text": "They lack online booking.", "evidence": ["site.read"]}
    ]
    payload["analysis"]["how_customers_reach_them"] = {
        "text": "A phone is on the listing.",
        "evidence": ["listing.phone_present"],
    }
    payload["qualification"]["need"] = {
        "rating": "unknown",
        "reason": "Website signals are unknown.",
        "evidence": ["site.read"],
    }
    payload["angles"] = []
    payload["verdict"] = "possible"
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research={"research_status": "failed", "research_summary": "HTTP 403"},
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    missing_text = " ".join(c["text"] for c in brief["analysis"]["missing"]).lower()
    assert "booking" not in missing_text
    unknown = " ".join(brief["analysis"]["unknown"]).lower()
    assert "unknown" in unknown or "not read" in unknown


@pytest.mark.asyncio
async def test_no_website_lead_still_gets_a_brief(monkeypatch):
    payload = _supported_brief_json()
    payload["verdict"] = "possible"
    payload["headline"] = "Acme Plumbing has no website on the listing"
    payload["analysis"]["how_customers_reach_them"] = {
        "text": "A phone is on the listing.",
        "evidence": ["listing.phone_present"],
    }
    payload["analysis"]["missing"] = [
        {"text": "The listing has no website URL.", "evidence": ["listing.website"]}
    ]
    payload["qualification"]["need"] = {
        "rating": "good",
        "reason": "The listing has no website URL.",
        "evidence": ["listing.website"],
    }
    payload["angles"] = [
        {
            "id": "a1",
            "title": "No website on the listing",
            "hook": "The listing has no website URL, so a searcher only sees the Google card.",
            "why_now": "The listing shows 86 Google reviews.",
            "service_key": "website",
            "evidence": ["listing.website", "listing.reviews"],
            "avoid": "Do not invent traffic numbers.",
        }
    ]
    payload["services"] = [
        {
            "key": "website",
            "reason": "The listing has no website URL.",
            "evidence": ["listing.website"],
            "confidence": 0.86,
        }
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(website_url=""),
        research=None,
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["facts"]["listing.website"]["value"] == "none on listing"
    assert brief["verdict"] in {"strong", "possible", "skip"}
    assert fake.calls


@pytest.mark.asyncio
async def test_invented_angle_with_bad_evidence_is_dropped(monkeypatch):
    payload = _supported_brief_json()
    payload["angles"].append(
        {
            "id": "a3",
            "title": "Made up",
            "hook": "You are losing 12 jobs a day.",
            "why_now": "Now.",
            "service_key": "crm",
            "evidence": ["listing.name"],
            "avoid": "",
        }
    )
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    hooks = " ".join(a["hook"] for a in brief["angles"])
    assert "12 jobs" not in hooks
    assert len(brief["angles"]) < 3 or all("12" not in a["hook"] for a in brief["angles"])


@pytest.mark.asyncio
async def test_fewer_than_two_angles_after_drops_is_allowed(monkeypatch):
    payload = _supported_brief_json()
    payload["verdict"] = "possible"
    payload["angles"] = [
        {
            "id": "a1",
            "title": "Invented",
            "hook": "You lose 99 jobs.",
            "why_now": "",
            "service_key": "booking",
            "evidence": ["site.booking"],
            "avoid": "",
        }
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["angles"] == []


# --- pitch -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_pitch_from_chosen_angle(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    pitch = await generate_pitch(
        SimpleNamespace(),
        brief=brief,
        angle_id=brief["angles"][0]["id"],
        business=_business(),
        contacts=_contacts(),
        profile=_profile(),
    )
    assert pitch["angle_id"] == brief["angles"][0]["id"]
    assert len(pitch["call_opener"].split()) < 35
    assert len(pitch["email_body"].split()) < 90
    assert pitch["email_subject"]
    assert pitch["follow_up"]
    assert 2 <= len(pitch["objections"]) <= 3
    assert pitch["next_step"]
    pitch_text = " ".join(
        [
            pitch["call_opener"],
            pitch["email_subject"],
            pitch["email_body"],
            pitch["follow_up"],
            pitch["next_step"],
        ]
    )
    assert "[" not in pitch_text
    blob = _prompt_blob(fake)
    assert SECRET_EMAIL not in blob
    assert SECRET_PHONE not in blob
    assert any(c["task"] == "pitch" for c in fake.calls)


@pytest.mark.asyncio
async def test_generate_pitch_unknown_angle_raises(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    with pytest.raises(ValueError, match="angle"):
        await generate_pitch(
            SimpleNamespace(),
            brief={"angles": [], "facts": {}},
            angle_id="a9",
            business=_business(),
            contacts=_contacts(),
            profile=_profile(),
        )


@pytest.mark.asyncio
async def test_pitch_strips_placeholders_and_invented_numbers(monkeypatch):
    fake = FakeComplete(
        pitch={
            "call_opener": "Hi [Name], you lose 40 jobs a week. I didn't see a way to book online.",
            "email_subject": "Hello [Business]",
            "email_body": "You lose 40 jobs a week. I didn't see a way to book online.",
            "follow_up": "The listing shows 86 Google reviews.",
            "objections": [
                {"objection": "Busy", "answer": "This takes two minutes."},
                {"objection": "Have a site", "answer": "I didn't see a way to book online."},
            ],
            "next_step": "Reply with a time.",
        }
    )
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    facts = build_facts(_business(), _research(), _contacts(), None)
    brief = {
        "angles": [
            {
                "id": "a1",
                "title": "Phone-only booking",
                "hook": "I didn't see a way to book online.",
                "why_now": "",
                "service_key": "booking",
                "evidence": ["site.booking"],
                "avoid": "",
            }
        ],
        "facts": facts,
        "verdict": "possible",
        "headline": "Phone only",
        "qualification": {},
    }
    pitch = await generate_pitch(
        SimpleNamespace(),
        brief=brief,
        angle_id="a1",
        business=_business(),
        contacts=_contacts(),
        profile=_profile(),
    )
    pitch_text = " ".join(
        [
            pitch["call_opener"],
            pitch["email_subject"],
            pitch["email_body"],
            pitch["follow_up"],
            pitch["next_step"],
        ]
    )
    assert "[" not in pitch_text
    assert "40" not in pitch_text
    assert "86" in pitch["follow_up"]


def _shown_blob(brief: dict) -> str:
    parts = [brief.get("headline") or ""]
    analysis = brief.get("analysis") or {}
    for key in ("what_they_do", "who_they_serve", "how_customers_reach_them"):
        parts.append((analysis.get(key) or {}).get("text") or "")
    for claim in (analysis.get("working") or []) + (analysis.get("missing") or []):
        parts.append(claim.get("text") or "")
    qual = brief.get("qualification") or {}
    for key in ("fit", "need", "ability_to_pay", "reachable", "timing"):
        parts.append((qual.get(key) or {}).get("reason") or "")
    for svc in brief.get("services") or []:
        parts.append(svc.get("reason") or "")
    for angle in brief.get("angles") or []:
        parts.extend(
            [
                angle.get("title") or "",
                angle.get("hook") or "",
                angle.get("cost") or "",
                angle.get("why_now") or "",
                angle.get("avoid") or "",
            ]
        )
    return " ".join(parts).lower()


def test_old_research_without_page_text_still_builds_facts():
    facts = build_facts(_business(), _research(), _contacts(), None)
    assert facts["site.booking"]["value"].startswith("I didn't see")
    assert "page.home" not in facts
    assert facts["unknown.years"]["value"] == "unknown"


def test_page_text_meta_headings_and_years_become_facts():
    research = _research()
    signals = json.loads(research["signals_json"])
    signals["website_title"] = "Northside Heat &amp; Air"
    signals["meta_description"] = "Family heating shop serving Oak Park since 1998."
    signals["headings"] = [
        "Schedule a visit",
        "Locally owned and family operated",
        "Financing available",
        "24/7 emergency service",
        "Satisfaction guaranteed",
        "Now hiring technicians",
        "See our 140 Google reviews",
        "Our locations",
    ]
    signals["page_text"] = {
        "/": "Northside Heat has served Oak Park since 1998. Call for a visit.",
        "/about": "We are a family operated shop. Ask about financing.",
        "/contact": "Reach the office during the day.",
    }
    research["signals_json"] = json.dumps(signals)
    research["website_title"] = "Northside Heat &amp; Air"
    facts = build_facts(_business(name="Northside Heat"), research, _contacts(), None)
    assert facts["site.title"]["value"] == "Northside Heat & Air"
    assert "Oak Park" in facts["site.meta"]["value"]
    assert "Schedule a visit" in facts["site.headings"]["value"]
    assert "Our locations" in facts["site.headings"]["value"]
    assert "page.home" in facts
    assert "page.about" in facts
    assert "since 1998" in facts["unknown.years"]["value"]
    family = facts["site.family"]["value"].lower()
    assert "family" in family or "locally owned" in family or "owner" in family
    assert "financing" in facts["site.financing"]["value"].lower()
    assert facts["site.emergency"]["value"]
    assert facts["site.guarantee"]["value"]
    assert facts["site.hiring"]["value"]
    assert facts["site.reviews_quoted"]["value"] == "140"
    values = " ".join(row["value"] for row in facts.values()).lower()
    labels = " ".join(row["label"] for row in facts.values()).lower()
    shown = values + " " + labels
    assert "form tag" not in shown
    assert "viewport" not in shown
    assert "pages that were read" not in shown
    assert "detected" not in shown
    assert SECRET_EMAIL not in json.dumps(facts)


def test_empty_profile_services_are_derived_from_description():
    facts = build_facts(_business(), _research(), _contacts(), None)
    profile = _profile(
        services=[],
        description="independent engineer building AI agents, voice AI, RAG knowledge systems and web apps",
    )
    rows = suggest_services(facts, profile)
    voice = next(row for row in rows if row["key"] == "voice_agent")
    assert voice["offered"] is True
    website_rows = [row for row in rows if row["key"] == "website"]
    # A readable site with a phone layout tag is not a website candidate.
    assert website_rows == []
    chatbot = [row for row in rows if row["key"] == "chatbot"]
    if chatbot:
        assert chatbot[0]["offered"] is True
        assert len(chatbot[0]["evidence"]) > 1


def test_chatbot_is_not_suggested_for_missing_chat_alone():
    research = _research()
    signals = json.loads(research["signals_json"])
    signals["has_booking"] = True
    signals["has_contact_form"] = True
    signals["has_chat"] = False
    research["signals_json"] = json.dumps(signals)
    research["has_booking"] = 1
    research["has_contact_form"] = 1
    facts = build_facts(_business(), research, _contacts(), None)
    keys = {row["key"] for row in suggest_services(facts, _profile())}
    assert "chatbot" not in keys


def test_parse_model_json_strips_fences_and_trailing_commas():
    raw = '```json\n{"verdict": "possible", "angles": [],}\n```'
    parsed = parse_model_json(raw)
    assert parsed["verdict"] == "possible"
    assert parsed["angles"] == []


@pytest.mark.asyncio
async def test_fenced_json_with_trailing_comma_needs_no_repair(monkeypatch):
    payload = _supported_brief_json()
    text = "```json\n" + json.dumps(payload)[:-1] + ",}\n```"
    fake = FakeComplete(brief_texts=[text])
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    brief_calls = [c for c in fake.calls if c["task"] == "lead_brief"]
    assert len(brief_calls) == 1
    assert brief["verdict"] in {"strong", "possible", "skip"}


@pytest.mark.asyncio
async def test_shown_text_avoids_banned_crawler_phrases(monkeypatch):
    payload = _supported_brief_json()
    payload["angles"][0]["hook"] = (
        "I didn't see an online booking signal on the pages that were read."
    )
    payload["angles"][0]["why_now"] = "No specific trigger is known."
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    blob = _shown_blob(brief)
    for phrase in BANNED_PHRASES:
        assert phrase not in blob
    assert brief["angles"]
    assert brief["angles"][0]["cost"]
    assert "no specific trigger" not in (brief["angles"][0].get("why_now") or "").lower()
    assert "worth a call" in brief["headline"].lower() or "call" in brief["headline"].lower()


@pytest.mark.asyncio
async def test_chat_only_angle_is_dropped(monkeypatch):
    payload = _supported_brief_json()
    payload["angles"] = [
        {
            "id": "a1",
            "title": "No chat",
            "hook": "I didn't see a chat widget.",
            "cost": "a visitor cannot type a question",
            "why_now": "",
            "service_key": "chatbot",
            "evidence": ["site.chat"],
            "avoid": "",
        }
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["angles"] == []


@pytest.mark.asyncio
async def test_unnamed_contact_with_phone_is_reachable_mixed(monkeypatch):
    payload = _supported_brief_json()
    payload["qualification"]["reachable"] = {
        "rating": "poor",
        "reason": "The contact first name is unknown.",
        "evidence": ["contact.first_name", "contact.has_phone"],
    }
    contacts = [
        {
            "full_name": "",
            "first_name": "",
            "title": "Business phone",
            "email": "",
            "phone": SECRET_PHONE,
            "is_primary": 1,
        }
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=contacts,
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["qualification"]["reachable"]["rating"] == "mixed"
    assert brief["verdict"] != "skip"


@pytest.mark.asyncio
async def test_franchise_or_many_locations_skips(monkeypatch):
    research = _research()
    signals = json.loads(research["signals_json"])
    signals["headings"] = ["A national franchise", "Our locations"]
    research["signals_json"] = json.dumps(signals)
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(name="Metro Comfort Franchise"),
        research=research,
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert brief["verdict"] == "skip"
    assert brief["angles"] == []
    assert "call" in brief["headline"].lower()


@pytest.mark.asyncio
async def test_large_owner_operated_mismatch_skips(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(review_count=2400, name="Harbor Home Services"),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(company_size_signals=["Small businesses", "Owner-operated"]),
    )
    assert brief["verdict"] == "skip"


@pytest.mark.asyncio
async def test_review_count_over_numeric_cap_stays_possible_not_skip(monkeypatch):
    payload = _supported_brief_json()
    payload["verdict"] = "possible"
    payload["qualification"]["fit"] = {
        "rating": "mixed",
        "reason": "The listing shows 620 Google reviews.",
        "evidence": ["listing.reviews"],
    }
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(review_count=620, photo_count=3),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(company_size_signals=["under 500 Google reviews"]),
    )
    assert brief["verdict"] != "skip"


def test_prompt_passes_seller_description_and_cost_rules():
    system = brief_system(_profile(services=[], description="builds voice AI and web apps"))
    assert "builds voice AI and web apps" in system
    assert "cost" in system
    assert "no specific trigger is known" in system
    user_profile = _profile(services=[], description="builds voice AI and web apps")
    from neocortex.scout.lead_brief_prompts import brief_user

    blob = brief_user(
        facts={"listing.name": {"label": "n", "value": "Oak", "source": "listing"}},
        suggested_services=[],
        profile=user_profile,
        icp=_icp(),
        basic_ok=True,
        basic_reason="",
    )
    assert "builds voice AI and web apps" in blob
    assert SECRET_EMAIL not in blob


def _walk_schema(node, path="$"):
    if isinstance(node, list):
        for i, item in enumerate(node):
            yield from _walk_schema(item, f"{path}[{i}]")
        return
    if not isinstance(node, dict):
        return
    yield path, node
    for key, value in node.items():
        yield from _walk_schema(value, f"{path}.{key}")


def test_strict_schemas_require_every_property_and_forbid_extras():
    from neocortex.scout.lead_brief import (
        BRIEF_JSON_SCHEMA,
        FACT_CHECK_JSON_SCHEMA,
        PITCH_JSON_SCHEMA,
    )

    unsupported = {
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "pattern",
        "format",
        "default",
        "minItems",
        "maxItems",
    }
    for schema in (BRIEF_JSON_SCHEMA, PITCH_JSON_SCHEMA, FACT_CHECK_JSON_SCHEMA):
        for path, node in _walk_schema(schema):
            if path.endswith(".properties") or path.endswith(".$defs"):
                continue
            assert not (unsupported & set(node)), path
            if "properties" in node or node.get("type") == "object":
                props = node.get("properties") or {}
                assert node.get("additionalProperties") is False, path
                assert set(node.get("required") or []) == set(props), path
    assert "title" in BRIEF_JSON_SCHEMA["$defs"]["AngleSchema"]["properties"]


def test_prompt_examples_are_invented_and_never_reused():
    system = brief_system(_profile())
    assert "must never be reused" in system
    assert "invented" in system.lower()
    for trade in ("Harbor Lane Dental", "Willow Creek", "Paws & Polish"):
        assert trade in system
    assert "140 reviews and 4 photos" not in system
    assert 'The site says "Schedule Now"' not in system
    pitch = pitch_system(_profile())
    assert "must never" in pitch and "reused" in pitch
    assert "Paws & Polish" in pitch


@pytest.mark.asyncio
async def test_generate_brief_sends_schema_reasoning_off_and_4000_tokens(monkeypatch):
    fake = FakeComplete()
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    brief_call = next(c for c in fake.calls if c["task"] == "lead_brief")
    check_call = next(c for c in fake.calls if c["task"] == "fact_check")
    assert brief_call["max_tokens"] == 4000
    assert brief_call["reasoning"] is False
    assert brief_call["json_schema"]["additionalProperties"] is False
    assert "headline" in brief_call["json_schema"]["properties"]
    assert check_call["reasoning"] is False
    assert check_call["json_schema"]["required"] == ["claims"]


@pytest.mark.asyncio
async def test_copied_example_angle_is_dropped(monkeypatch):
    payload = _supported_brief_json()
    payload["angles"] = [
        {
            "id": "a1",
            "title": "Reviews vs listing photos",
            "hook": "Harbor Lane Dental's Google listing shows 92 reviews and 3 photos.",
            "cost": "Someone comparing two practices sees the reviews, then almost no pictures of the rooms or the team.",
            "why_now": "",
            "service_key": "google_profile",
            "evidence": ["listing.reviews", "listing.photos"],
            "avoid": "",
        },
        payload["angles"][0],
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(review_count=92, photo_count=3),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    hooks = " ".join(a["hook"] for a in brief["angles"])
    assert "Harbor Lane Dental" not in hooks
    assert brief["angles"]


@pytest.mark.asyncio
async def test_unsupported_headline_inference_falls_back_to_facts(monkeypatch):
    payload = _supported_brief_json()
    payload["headline"] = "Acme Plumbing relies on manual scheduling and phone calls."
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert "manual scheduling" not in brief["headline"].lower()
    assert "relies on" not in brief["headline"].lower()
    assert "Acme Plumbing" in brief["headline"]
    assert "Worth a call" in brief["headline"] or "call" in brief["headline"].lower()
    check_call = next(c for c in fake.calls if c["task"] == "fact_check")
    user = json.loads(check_call["messages"][-1]["content"])
    # Dropped before the checker when the inference is local; surviving headlines are judged.
    ids = [row["id"] for row in user.get("claims") or []]
    assert "qualification.need" in ids
    assert "services.0" in ids


@pytest.mark.asyncio
async def test_fact_check_drops_unsupported_headline(monkeypatch):
    payload = _supported_brief_json()
    payload["headline"] = "Worth a call: the owner clearly hates paperwork."

    def check_payload(claims):
        return {"claims": [{"id": claim["id"], "why": "judged", "verdict": "ok" if claim["id"] != "headline" else "wrong"} for claim in claims]}

    fake = FakeComplete(brief=payload)
    original = fake.__call__

    async def wrapped(env, *, task, messages, max_tokens=2048, operation=None, credits=1.0, json_schema=None, reasoning=None, **kwargs):
        if task == "fact_check":
            fake.calls.append(
                {
                    "task": task,
                    "messages": messages,
                    "operation": operation,
                    "max_tokens": max_tokens,
                    "json_schema": json_schema,
                    "reasoning": reasoning,
                }
            )
            user = json.loads(messages[-1]["content"])
            ids = [c["id"] for c in user.get("claims") or []]
            assert "headline" in ids
            return json.dumps(check_payload(user.get("claims") or [])), _CHECK_PLAN
        return await original(
            env,
            task=task,
            messages=messages,
            max_tokens=max_tokens,
            operation=operation,
            credits=credits,
            json_schema=json_schema,
            reasoning=reasoning,
        )

    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", wrapped)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    assert "hates paperwork" not in brief["headline"].lower()
    assert "Acme Plumbing" in brief["headline"]


@pytest.mark.asyncio
async def test_didnt_see_rule_applies_to_headline_checks_and_services(monkeypatch):
    payload = _supported_brief_json()
    payload["headline"] = "Worth a call: they lack online booking."
    payload["qualification"]["need"] = {
        "rating": "good",
        "reason": "They lack a way to book online.",
        "evidence": ["site.booking"],
    }
    payload["services"] = [
        {
            "key": "booking",
            "reason": "They lack online booking.",
            "evidence": ["site.booking"],
            "confidence": 0.8,
        }
    ]
    fake = FakeComplete(brief=payload)
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        SimpleNamespace(),
        business=_business(),
        research=_research(),
        contacts=_contacts(),
        enrichment=None,
        profile=_profile(),
        icp=_icp(),
    )
    blob = _shown_blob(brief)
    assert "lack" not in blob
    assert "i didn't see" in (brief["qualification"]["need"]["reason"] or "").lower()
    assert "i didn't see" in (brief["services"][0]["reason"] or "").lower()
    assert "lack" not in brief["headline"].lower()



def test_skip_headline_gives_the_real_reason():
    from neocortex.scout.lead_brief import _founder_headline

    qualification = {
        "fit": {"rating": "unknown", "reason": "Not enough cited facts.", "evidence": []},
        "need": {"rating": "poor", "reason": "I could not read the website, so I have no proof. More text."},
    }
    assert _founder_headline("skip", "", "", qualification) == (
        "Not worth a call: I could not read the website, so I have no proof."
    )
    assert "rule-out list" in _founder_headline("skip", "", 'on your rule-out list, "Franchise".', qualification)
    assert _founder_headline("skip", "", "", {}) == "Not worth a call: I found no clear problem to open with."


def test_clipped_text_ends_at_a_pause():
    from neocortex.scout.lead_brief import _clip_words

    assert _clip_words("one two three four, five six", 5) == "one two three four"
    assert _clip_words("one two three", 5) == "one two three"


@pytest.mark.asyncio
async def test_failed_fact_check_is_marked_not_hidden(monkeypatch):
    fake = FakeComplete(brief=_supported_brief_json(), check={"nonsense": True})
    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", fake)
    brief = await generate_brief(
        object(), business=_business(), research=_research(), contacts=_contacts(),
        enrichment=None, profile=_profile(), icp=_icp(),
    )
    assert brief["models"]["check"] == ""
    assert brief["models"]["brief"]
    assert brief["angles"]


def _checks(**ratings):
    base = {"fit": "good", "need": "mixed", "ability_to_pay": "mixed", "reachable": "mixed", "timing": "unknown"}
    return {key: {"rating": value, "reason": "x", "evidence": ["site.booking"]} for key, value in (base | ratings).items()}


@pytest.mark.parametrize(
    ("model_says", "ratings", "angles", "skip_reason", "expected"),
    [
        ("possible", {}, 3, "", "strong"),  # a cautious model does not hide a good lead
        ("strong", {"fit": "mixed"}, 3, "", "possible"),
        ("strong", {"need": "unknown"}, 3, "", "possible"),
        ("strong", {"reachable": "unknown"}, 3, "", "possible"),
        ("strong", {"ability_to_pay": "poor"}, 3, "", "possible"),
        ("strong", {}, 1, "", "possible"),
        ("strong", {"fit": "poor"}, 3, "", "skip"),
        ("skip", {}, 3, "", "skip"),
        ("strong", {"need": "good"}, 3, "on your rule-out list", "skip"),
    ],
)
def test_verdict_comes_from_the_checks(model_says, ratings, angles, skip_reason, expected):
    from neocortex.scout.lead_brief import _apply_verdict

    verdict, score = _apply_verdict(model_says, _checks(**ratings), skip_reason, angles)
    assert verdict == expected
    assert {"strong": score >= 60, "possible": score <= 59, "skip": score <= 40}[expected]


def test_need_is_restored_from_verified_angles_only_when_its_text_was_dropped():
    from neocortex.scout.lead_brief import _restore_need, _unknown_check

    angles = [{"hook": "I didn't see a way to book online.", "evidence": ["site.booking"]}] * 2
    dropped = {"need": _unknown_check()}
    _restore_need(dropped, angles)
    assert dropped["need"] == {"rating": "mixed", "reason": angles[0]["hook"], "evidence": ["site.booking"]}
    judged = {"need": {"rating": "unknown", "reason": "The site could not be read.", "evidence": ["site.read"]}}
    _restore_need(judged, angles)
    assert judged["need"]["rating"] == "unknown"
    too_few = {"need": _unknown_check()}
    _restore_need(too_few, angles[:1])
    assert too_few["need"]["rating"] == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("lazy_replies", [1, 5])
async def test_checker_that_stops_early_is_asked_again_and_never_wipes_the_brief(monkeypatch, lazy_replies):
    fake = FakeComplete(brief=_supported_brief_json())
    asked: list[int] = []

    async def stops_early(env, *, task, messages, **kwargs):
        if task != "fact_check":
            return await fake(env, task=task, messages=messages, **kwargs)
        claims = json.loads(messages[-1]["content"])["claims"]
        asked.append(len(claims))
        judged = claims[:1] if len(asked) <= lazy_replies else claims
        rows = [{"id": c["id"], "why": "cited", "verdict": "ok"} for c in judged]
        return json.dumps({"claims": rows}), _CHECK_PLAN

    monkeypatch.setattr("neocortex.scout.lead_brief.chat_complete", stops_early)
    brief = await generate_brief(
        object(), business=_business(), research=_research(), contacts=_contacts(),
        enrichment=None, profile=_profile(), icp=_icp(),
    )
    assert asked == [asked[0], asked[0] - 1]
    assert brief["angles"]
    assert bool(brief["models"]["check"]) is (lazy_replies == 1)


def test_one_bad_sentence_does_not_cost_the_rating():
    from neocortex.scout.lead_brief import _check

    facts = {"listing.reviews": {"label": "Reviews", "value": "162", "source": "listing"}}
    raw = {"rating": "good", "reason": "It has 162 reviews. That is under 500.", "evidence": ["listing.reviews"]}
    assert _check(raw, facts) == {"rating": "good", "reason": "It has 162 reviews.", "evidence": ["listing.reviews"]}
    assert _check(raw | {"reason": "That is under 500."}, facts)["rating"] == "unknown"


def test_prompt_drops_old_review_maximum_and_checker_sees_the_target():
    from neocortex.scout.lead_brief_prompts import _icp_block, seller_facts

    icp = {"target_industries": ["Dental"], "company_size_signals": ["under 500 Google reviews", "Owner-run"]}
    assert _icp_block(icp)["company_size_signals"] == ["Owner-run"]
    assert "Dental" in seller_facts(None, icp)["seller.target"]["value"]
    assert seller_facts(None, None) == {}


def test_first_job_needs_a_verified_reason_and_no_invented_price():
    from neocortex.scout.lead_brief import _first_job

    facts = {"site.booking": {"label": "Booking", "value": "I didn't see a way to book online", "source": "site"}}
    raw = {
        "offer": "Add a booking page for one service, done in 3 days.",
        "why": "I didn't see a way to book online.",
        "then": "Booking for every service.",
        "evidence": ["site.booking"],
    }
    assert _first_job(raw, facts, None) == raw
    assert _first_job(raw | {"evidence": ["made.up"]}, facts, None)["offer"] == ""
    assert _first_job(raw | {"offer": "A booking page for $500."}, facts, None)["offer"] == ""
    assert _first_job(raw | {"offer": "A booking page for $500."}, facts, {"pricing": "Booking page: $500"})["offer"]
    assert _first_job(None, facts, None)["offer"] == ""


def test_unknown_budget_does_not_block_a_strong_verdict():
    from neocortex.scout.lead_brief import _apply_verdict

    assert _apply_verdict("possible", _checks(ability_to_pay="unknown"), "", 2)[0] == "strong"
