"""Tests for `neocortex.scout.dossier.run_generate_dossier`."""

from __future__ import annotations

import json

import pytest

from scout_fakes import FakeRawD1Binding
from neocortex.db.d1 import D1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.scout.dossier import run_generate_dossier


class _FakeAI:
    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple] = []

    async def run(self, model: str, payload: dict):
        self.calls.append((model, payload))
        return {"response": self.response}


class _FakeEnv:
    def __init__(self, ai_response: str) -> None:
        self.DB = FakeRawD1Binding()
        self.AI = _FakeAI(ai_response)


@pytest.mark.asyncio
async def test_dossier_uses_icp_fk_and_persists(monkeypatch):
    env = _FakeEnv(
        json.dumps(
            {
                "angle": "booking gaps",
                "call_opener": "Quick question about booking.",
                "email_snippet": "Saw a few online gaps.",
                "talk_track": ["reviews", "booking", "forms"],
            }
        )
    )
    db = D1(env.DB)

    profile = await ProfilesRepo(db).create(name="Ittisafur Consulting")
    icp = await IcpsRepo(db).create(
        profile_id=profile["id"],
        title="ICP",
        prompt="plumbers",
        icp={
            "messaging_angles": ["online visibility"],
            "call_opener": "ICP opener",
            "email_opener": "ICP email",
            "target_industries": ["plumbing"],
            "geographies": [],
            "pain_hypotheses": [],
        },
    )
    campaign = await CampaignsRepo(db).create(
        name="TX plumbers",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        atlas_icp_id=icp["id"],
        atlas_icp_json="",
    )
    biz = await BusinessesRepo(db).create(
        name="Acme Plumbing",
        industry="plumbing",
        city="Austin",
        state="TX",
        website_url="https://acme.example",
        rating=3.5,
        review_count=3,
    )
    await BusinessesRepo(db).update_gbp_claim(
        biz["id"],
        claim_status="unclaimed",
        snippet="unclaimed listing",
        rating=3.5,
        review_count=3,
    )
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    await PainPointsRepo(db).insert_many(
        biz["id"], [{"title": "No form", "description": "x", "confidence": 0.8}]
    )

    result = await run_generate_dossier(env, biz["id"])
    assert result["ok"] is True
    assert result["skipped"] is False
    dossier = result["dossier"]
    assert dossier["status"] == "ready"
    assert dossier["angle"] == "booking gaps"
    assert dossier["icp_id"] == icp["id"]
    assert dossier["icp_snapshot"]["messaging_angles"] == ["online visibility"]
    assert "unclaimed" in " ".join(dossier["gbp_gaps"]).lower() or any(
        "unclaimed" in g.lower() for g in dossier["gbp_gaps"]
    )

    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "outreach_ready"
    assert env.AI.calls  # Workers AI was invoked


@pytest.mark.asyncio
async def test_dossier_skip_when_ready():
    env = _FakeEnv('{"angle":"x","call_opener":"y","email_snippet":"z","talk_track":[]}')
    db = D1(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", website_url="https://acme.example")
    await LeadDossiersRepo(db).upsert(
        biz["id"], status="ready", angle="existing", call_opener="hi", email_snippet="hey"
    )

    result = await run_generate_dossier(env, biz["id"], force=False)
    assert result["skipped"] is True
    assert result["dossier"]["angle"] == "existing"
    assert not env.AI.calls
