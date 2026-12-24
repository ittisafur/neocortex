"""Tests for `neocortex.scout.analysis.run_business_analysis`."""

from __future__ import annotations

import json

import pytest

from scout_fakes import FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
import neocortex.scout.analysis as analysis_module
from neocortex.scout.analysis import run_business_analysis


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)
        self.AI = object()


async def _seed_researched(env: _FakeEnv) -> str:
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme Plumbing",
        industry="plumbing",
        website_url="https://acme.example",
        phone="555-0100",
    )
    await BusinessResearchRepo(db).upsert(
        biz["id"],
        research_status="completed",
        researched_at="2026-01-01T00:00:00+00:00",
        conversion_score=40,
        lead_capture_score=35,
        technical_score=50,
        mobile_score=40,
        seo_score=45,
        has_contact_form=0,
        has_booking=0,
        signals_json=json.dumps({"evidence": ["no form"], "has_booking": False}),
        evidence_json=json.dumps(["no form"]),
    )
    return biz["id"]


@pytest.mark.asyncio
async def test_analysis_requires_completed_research(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="X", website_url="https://x.example")

    with pytest.raises(ValueError, match="Research must be completed"):
        await run_business_analysis(env, biz["id"])


@pytest.mark.asyncio
async def test_analysis_persists_pains_opps_and_score(monkeypatch):
    env = _FakeEnv()
    biz_id = await _seed_researched(env)

    async def _fake_analyze(env, payload):
        return {
            "summary": "Weak capture",
            "observations": [{"statement": "No form", "evidence": "x", "confidence": 0.9}],
            "pain_points": [
                {
                    "category": "lead_capture",
                    "title": "No contact form",
                    "description": "Homepage has no form",
                    "evidence": "html",
                    "confidence": 0.85,
                }
            ],
            "opportunities": [
                {
                    "service_category": "LEAD_CAPTURE",
                    "title": "Add form",
                    "description": "Install a contact form",
                    "evidence": "html",
                    "confidence": 0.8,
                }
            ],
        }

    monkeypatch.setattr(analysis_module, "analyze_website", _fake_analyze)

    result = await run_business_analysis(env, biz_id)
    assert result["ok"] is True
    assert result["summary"] == "Weak capture"
    assert len(result["pain_points"]) == 1
    assert len(result["opportunities"]) == 1
    assert result["opportunities"][0]["service_category"] == "LEAD_CAPTURE"
    assert result["score"]["overall_score"] >= 0

    db = Database(env.DB)
    score = await LeadScoresRepo(db).get_by_business_id(biz_id)
    assert score is not None
    biz = await BusinessesRepo(db).get(biz_id)
    assert biz["lifecycle_status"] in ("qualified", "discovered")
