"""Tests for `neocortex.knowledge.icp_generation` — `extract_json`,
`profile_to_context` (pure functions) and `generate_icp` against a fake env
(happy path, missing profile, repair-pass success, repair-pass failure).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from sqlite_fakes import IcpGenerationDb as _FakeDB

from neocortex.knowledge.icp_generation import extract_json, generate_icp, profile_to_context

# --- extract_json ------------------------------------------------------------


def test_extract_json_parses_fenced_json_block():
    raw = '```json\n{"target_industries": ["hvac"], "geographies": [], "pain_hypotheses": []}\n```'
    assert extract_json(raw) == {
        "target_industries": ["hvac"],
        "geographies": [],
        "pain_hypotheses": [],
    }


def test_extract_json_parses_bare_fenced_block_without_json_tag():
    raw = '```\n{"a": 1}\n```'
    assert extract_json(raw) == {"a": 1}


def test_extract_json_parses_bare_json_without_fence():
    raw = 'Sure, here is the JSON: {"a": 1, "b": [1, 2]} Hope that helps!'
    assert extract_json(raw) == {"a": 1, "b": [1, 2]}


def test_extract_json_raises_when_no_braces_present():
    with pytest.raises(ValueError):
        extract_json("no json object here at all")


def test_extract_json_raises_on_malformed_json():
    with pytest.raises(ValueError):
        extract_json("{not: valid, json}")


# --- profile_to_context -------------------------------------------------------


def test_profile_to_context_full_profile():
    profile = {
        "name": "Acme Plumbing",
        "description": "Residential plumbing experts",
        "service_areas": "Austin, TX",
        "pricing": "$$ mid-range",
        "hours": "Mon-Fri 8-5",
        "guarantees": "100% satisfaction",
        "benefits": "Fast response",
        "sales_tone": "Friendly, direct",
        "website_url": "https://acme.example",
        "services": [{"name": "Drain cleaning"}, {"name": "Water heater repair"}],
        "faqs": [{"q": "Do you offer emergency service?", "a": "Yes, 24/7."}],
        "qualification_questions": ["What's the issue?", "When did it start?"],
        "objection_responses": [{"objection": "Too expensive", "response": "We offer financing."}],
    }

    context = profile_to_context(profile)

    assert "Company: Acme Plumbing" in context
    assert "Description: Residential plumbing experts" in context
    assert "Service areas: Austin, TX" in context
    assert "Website: https://acme.example" in context
    assert "Services: Drain cleaning, Water heater repair" in context
    assert "Q: Do you offer emergency service?" in context
    assert "A: Yes, 24/7." in context
    assert "Qualification questions: What's the issue?; When did it start?" in context
    assert "Too expensive" in context and "We offer financing." in context


def test_profile_to_context_mostly_empty_profile_skips_blank_fields():
    profile = {"name": "Bare Co"}

    context = profile_to_context(profile)

    # Only the name plus the seller line (no `kind` reads as the DB default,
    # freelancer); every blank optional field is skipped.
    lines = context.split("\n")
    assert lines[0] == "Company: Bare Co"
    assert len(lines) == 2 and lines[1].startswith("Seller: Bare Co is an independent freelancer")


def test_profile_to_context_freelancer_speaks_in_first_person_singular():
    context = profile_to_context({"name": "Jane Doe Design", "kind": "freelancer"})

    assert "Seller: Jane Doe Design is an independent freelancer" in context
    assert '"I"' in context
    assert 'Never say "we" or "our team"' in context


def test_profile_to_context_agency_speaks_as_the_team():
    context = profile_to_context({"name": "Northwind Studio", "kind": "agency"})

    assert "Seller: Northwind Studio is a small agency" in context
    assert '"we", "our team"' in context
    assert "independent freelancer," not in context


# --- generate_icp --------------------------------------------------------------

_VALID_ICP_JSON = {
    "target_industries": ["hvac"],
    "geographies": [{"state": "TX"}],
    "company_size_signals": ["10-50 employees"],
    "pain_hypotheses": ["slow dispatch"],
    "disqualifiers": ["DIY-only"],
    "qualification_questions": ["What's your current provider?"],
    "messaging_angles": ["faster response"],
    "objection_handlers": [{"objection": "too expensive", "response": "we offer financing"}],
    "call_opener": "Hi, this is...",
    "email_opener": "Hey there,",
    "discovery_hints": {"industries": ["hvac"]},
}


def _profile_row(profile_id: str, name: str = "Acme Plumbing") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "id": profile_id,
        "name": name,
        "description": "",
        "service_areas": "",
        "pricing": "",
        "hours": "",
        "guarantees": "",
        "benefits": "",
        "booking_rules": "",
        "prohibited_claims": "",
        "sales_tone": "",
        "services_json": "[]",
        "faqs_json": "[]",
        "qualification_questions_json": "[]",
        "objection_responses_json": "[]",
        "escalation_phone": "",
        "escalation_email": "",
        "website_url": "",
        "created_at": now,
        "updated_at": now,
    }


class _FakeAI:
    """Fake `env.AI` — handles the embedding call `search_knowledge` makes
    (always, regardless of VECTORIZE) and returns queued chat-completion
    responses in order for every other model call."""

    def __init__(self, chat_responses: list[dict]) -> None:
        self._chat_responses = list(chat_responses)
        self.calls: list[tuple[str, dict]] = []

    async def run(self, model: str, payload: dict) -> dict:
        self.calls.append((model, payload))
        if "text" in payload:
            texts = payload["text"]
            return {"data": [[0.1, 0.2] for _ in texts]}
        return self._chat_responses.pop(0)


class _FakeEnv:
    def __init__(self, db: _FakeDB, ai: _FakeAI) -> None:
        self.DB = db
        self.AI = ai
        # No VECTORIZE binding -> search_knowledge falls straight through
        # to the (empty) keyword path, same as a real deployment where
        # Vectorize isn't configured for a given env/profile yet.


@pytest.mark.asyncio
async def test_generate_icp_happy_path():
    profile_id = "prof_1"
    db = _FakeDB(profiles={profile_id: _profile_row(profile_id)})
    ai = _FakeAI(chat_responses=[{"response": json.dumps(_VALID_ICP_JSON)}])
    env = _FakeEnv(db, ai)

    result = await generate_icp(env, profile_id=profile_id, prompt="Find me HVAC leads", title="")

    assert result["profile_id"] == profile_id
    assert result["icp"] == _VALID_ICP_JSON
    assert result["title"].startswith("Acme Plumbing ICP")
    # Usage was recorded exactly once for the successful workers-ai call.
    assert len(db.usage_rows) == 1
    assert db.usage_rows[0]["provider"] == "workers-ai"
    assert db.usage_rows[0]["operation"] == "icp_generation"


@pytest.mark.asyncio
async def test_generate_icp_uses_explicit_title_when_given():
    profile_id = "prof_1"
    db = _FakeDB(profiles={profile_id: _profile_row(profile_id)})
    ai = _FakeAI(chat_responses=[{"response": json.dumps(_VALID_ICP_JSON)}])
    env = _FakeEnv(db, ai)

    result = await generate_icp(env, profile_id=profile_id, prompt="x", title="My Custom Title")

    assert result["title"] == "My Custom Title"


@pytest.mark.asyncio
async def test_generate_icp_raises_for_missing_profile():
    db = _FakeDB(profiles={})
    ai = _FakeAI(chat_responses=[])
    env = _FakeEnv(db, ai)

    with pytest.raises(ValueError, match="profile not found"):
        await generate_icp(env, profile_id="does-not-exist", prompt="x")

    assert ai.calls == []  # never even tried to call the model


@pytest.mark.asyncio
async def test_generate_icp_repair_pass_recovers_from_bad_first_response():
    profile_id = "prof_1"
    db = _FakeDB(profiles={profile_id: _profile_row(profile_id)})
    ai = _FakeAI(
        chat_responses=[
            {"response": "not json at all, sorry"},
            {"response": json.dumps(_VALID_ICP_JSON)},
        ]
    )
    env = _FakeEnv(db, ai)

    result = await generate_icp(env, profile_id=profile_id, prompt="x")

    assert result["icp"] == _VALID_ICP_JSON
    # One embedding call + two chat completion calls (first + repair).
    chat_calls = [c for c in ai.calls if "messages" in c[1]]
    assert len(chat_calls) == 2
    # The repair call includes the model's own bad output as an assistant
    # turn plus a new user turn describing the error.
    repair_messages = chat_calls[1][1]["messages"]
    assert repair_messages[-2] == {"role": "assistant", "content": "not json at all, sorry"}
    assert repair_messages[-1]["role"] == "user"


@pytest.mark.asyncio
async def test_generate_icp_raises_when_both_attempts_fail():
    profile_id = "prof_1"
    db = _FakeDB(profiles={profile_id: _profile_row(profile_id)})
    ai = _FakeAI(
        chat_responses=[
            {"response": "garbage"},
            {"response": "still garbage"},
        ]
    )
    env = _FakeEnv(db, ai)

    with pytest.raises(ValueError, match="ICP generation failed after repair"):
        await generate_icp(env, profile_id=profile_id, prompt="x")

    # Never persisted; usage is still recorded for each live completion
    # (tokens spent even when JSON parse fails).
    assert db.icps == {}
    assert len(db.usage_rows) == 2
    assert {r["operation"] for r in db.usage_rows} == {
        "icp_generation",
        "icp_generation_repair",
    }


@pytest.mark.asyncio
async def test_generate_icp_raises_when_first_response_has_wrong_shape():
    profile_id = "prof_1"
    db = _FakeDB(profiles={profile_id: _profile_row(profile_id)})
    # Valid JSON, but missing the required top-level keys -> shape check
    # fails, triggers the repair pass, which also comes back wrong-shaped.
    bad_shape = {"response": json.dumps({"something_else": True})}
    ai = _FakeAI(chat_responses=[bad_shape, bad_shape])
    env = _FakeEnv(db, ai)

    with pytest.raises(ValueError, match="ICP generation failed after repair"):
        await generate_icp(env, profile_id=profile_id, prompt="x")


@pytest.mark.asyncio
async def test_title_reaches_the_model(monkeypatch):
    """A title like "Texas Home Services" names the customer; without it the
    model fell back to the seller's own country and industries."""
    from types import SimpleNamespace

    import neocortex.knowledge.icp_generation as mod

    sent: list[str] = []

    async def chat(_env, *, messages, **_kw):
        sent.append(messages[-1]["content"])
        return json.dumps(_VALID_ICP_JSON), {}

    async def no_snippets(*_a, **_kw):
        return {"snippets": mod.NO_COMPANY_INFO}

    monkeypatch.setattr(mod, "chat_complete", chat)
    monkeypatch.setattr(mod, "search_knowledge", no_snippets)
    env = SimpleNamespace(DB=_FakeDB({"p1": _profile_row("p1")}))
    await mod.generate_icp(
        env, profile_id="p1", prompt="Help with turnover", title="Texas Home Services"
    )
    assert "Operator title:\nTexas Home Services" in sent[0]


@pytest.mark.asyncio
async def test_generate_icp_llm_database_error_hides_sql(monkeypatch):
    from sqlalchemy.exc import OperationalError

    import neocortex.knowledge.icp_generation as mod

    leak = OperationalError(
        "SELECT daily_cap FROM provider_usage",
        {},
        Exception("D1 Worker query failed: D1_ERROR: no"),
    )

    async def chat(*_a, **_kw):
        raise leak

    async def no_snippets(*_a, **_kw):
        return {"snippets": mod.NO_COMPANY_INFO}

    monkeypatch.setattr(mod, "chat_complete", chat)
    monkeypatch.setattr(mod, "search_knowledge", no_snippets)
    env = type("Env", (), {"DB": _FakeDB({"p1": _profile_row("p1")})})()

    with pytest.raises(ValueError) as caught:
        await mod.generate_icp(env, profile_id="p1", prompt="x")

    message = str(caught.value)
    assert message.startswith("LLM call failed for icp_generation:")
    assert "D1 Worker query failed: D1_ERROR: no" in message
    assert "SELECT daily_cap" not in message
    assert "[SQL:" not in message
