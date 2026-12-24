"""Tests for Scout insights service + `/api/insights/*` route module."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeRawD1Binding, _new_sqlite_conn

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_ROOT = Path(__file__).resolve().parents[2]
_SCOUT_AI_MIGRATION = _ROOT / "infra" / "migrations" / "0004_scout_ai.sql"


class _FakeRequest:
    def __init__(self, url: str = "", headers: dict | None = None) -> None:
        self.url = url
        self.headers = headers or {}


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


def _seed_conn():
    """Fresh sqlite with 0001+0003 (via FakeD1 helper) plus 0004 for
    lead_scores / lead_dossiers."""
    conn = _new_sqlite_conn()
    conn.executescript(_SCOUT_AI_MIGRATION.read_text())
    conn.commit()

    now = "2026-10-18T00:00:00+00:00"
    conn.execute(
        "INSERT INTO campaigns (id, name, industry, created_at, updated_at) "
        "VALUES ('camp_1', 'Plumbers', 'plumbing', ?, ?)",
        (now, now),
    )
    businesses = [
        ("biz_1", "Acme Plumbing", "plumbing", "TX", "Austin", "unclaimed", "discovered"),
        ("biz_2", "Beta HVAC", "hvac", "TX", "Dallas", "claimed", "qualified"),
        ("biz_3", "Gamma Roofing", "roofing", "CA", "LA", "unknown", "meeting_booked"),
        ("biz_4", "Delta Plumbing", "plumbing", "TX", "Austin", "claimed", "won"),
    ]
    for bid, name, industry, state, city, gbp, lifecycle in businesses:
        conn.execute(
            """
            INSERT INTO businesses (
              id, name, industry, state, city, gbp_claim_status,
              lifecycle_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (bid, name, industry, state, city, gbp, lifecycle, now, now),
        )

    conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, status, added_at) "
        "VALUES ('cl_1', 'camp_1', 'biz_1', 'discovered', ?)",
        (now,),
    )
    conn.execute(
        "INSERT INTO campaign_leads (id, campaign_id, business_id, status, added_at) "
        "VALUES ('cl_2', 'camp_1', 'biz_2', 'qualified', ?)",
        (now,),
    )

    conn.execute(
        """
        INSERT INTO lead_scores (
          id, business_id, overall_score, scored_at
        ) VALUES ('ls_1', 'biz_2', 0.75, ?)
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO lead_scores (
          id, business_id, overall_score, scored_at
        ) VALUES ('ls_2', 'biz_3', 0.9, ?)
        """,
        (now,),
    )

    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_1', 'biz_2', 'camp_1', 'draft', 'gbp_gap', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_2', 'biz_3', 'camp_1', 'draft', 'gbp_gap', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_3', 'biz_4', 'camp_1', 'draft', 'speed_to_lead', ?, ?)
        """,
        (now, now),
    )

    conn.execute(
        """
        INSERT INTO provider_usage (
          id, provider, operation, credits_used, estimated_cost_usd, meta_json, created_at
        ) VALUES ('pu_1', 'google_places', 'search', 2.0, 0.04, '{}', ?)
        """,
        (now,),
    )
    conn.execute(
        """
        INSERT INTO provider_usage (
          id, provider, operation, credits_used, estimated_cost_usd, meta_json, created_at
        ) VALUES ('pu_2', 'workers-ai', 'score', 1.0, 0.01, '{}', ?)
        """,
        (now,),
    )
    conn.commit()
    return conn


def _body(response: Any) -> dict:
    return json.loads(response.body)


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = _FakeEnv()
    response = await handle(_FakeRequest(), env, "/api/other", "GET")
    assert response.status == 404
    assert json.loads(response.body) == {"error": "not found", "path": "/api/other"}


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    response = await handle(_FakeRequest(), env, "/api/insights/funnel", "GET")
    assert response.status == 401


@pytest.mark.asyncio
async def test_funnel_empty():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/funnel", "GET")
    body = _body(response)
    assert response.status == 200
    assert body["lifecycle"] == []
    assert body["handoffs"] == []
    assert body["campaignId"] is None


@pytest.mark.asyncio
async def test_funnel_with_seeded_lifecycle():
    env = _FakeEnv(_seed_conn())
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/funnel", "GET")
    body = _body(response)
    assert response.status == 200
    stages = {row["stage"]: row["count"] for row in body["lifecycle"]}
    assert stages["discovered"] == 1
    assert stages["qualified"] == 1
    assert stages["meeting_booked"] == 1
    assert stages["won"] == 1
    assert body["handoffs"] == []


@pytest.mark.asyncio
async def test_funnel_filtered_by_campaign():
    env = _FakeEnv(_seed_conn())
    response = await handle(
        _FakeRequest(url="/api/insights/funnel?campaignId=camp_1", headers=_auth_headers(env)),
        env,
        "/api/insights/funnel",
        "GET",
    )
    body = _body(response)
    assert body["campaignId"] == "camp_1"
    stages = {row["stage"]: row["count"] for row in body["lifecycle"]}
    assert stages == {"discovered": 1, "qualified": 1}
    assert body["handoffs"] == []


@pytest.mark.asyncio
async def test_segments_shape():
    env = _FakeEnv(_seed_conn())
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/segments", "GET")
    body = _body(response)
    assert response.status == 200
    assert set(body.keys()) == {"byIndustry", "byGeo", "byGbp", "byScore"}

    by_industry = {row["industry"]: row for row in body["byIndustry"]}
    assert by_industry["plumbing"]["leads"] == 2
    assert by_industry["plumbing"]["booked"] == 1  # biz_4 won
    assert by_industry["hvac"]["engaged"] == 0
    assert by_industry["roofing"]["booked"] == 1

    by_score = {row["score_band"]: row for row in body["byScore"]}
    assert by_score["0.6-0.8"]["leads"] == 1
    assert by_score["0.8+"]["leads"] == 1
    assert by_score["0.8+"]["booked"] == 1


@pytest.mark.asyncio
async def test_angles_shape():
    env = _FakeEnv(_seed_conn())
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/angles", "GET")
    body = _body(response)
    assert response.status == 200
    assert "angles" in body
    by_angle = {row["angle"]: row for row in body["angles"]}
    assert by_angle["gbp_gap"]["dossiers"] == 2
    assert by_angle["gbp_gap"]["engaged"] == 0
    assert by_angle["gbp_gap"]["booked"] == 0
    assert by_angle["speed_to_lead"]["dossiers"] == 1


@pytest.mark.asyncio
async def test_costs_shape():
    env = _FakeEnv(_seed_conn())
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/costs", "GET")
    body = _body(response)
    assert response.status == 200
    assert body["qualifiedLeads"] == 3  # qualified + meeting_booked + won
    assert body["bookedCalls"] == 0
    assert body["manyReachPushes"] == 0
    assert body["notes"]["voiceUsdPerMin"] == 0.012
    providers = {row["provider"]: row for row in body["providerUsage"]}
    assert providers["google_places"]["units"] == 2.0
    assert providers["google_places"]["events"] == 1


@pytest.mark.asyncio
async def test_segments_and_angles_keep_blank_and_unknown_apart():
    """Old SQL grouped by the raw column, so '' and 'unknown' stayed two rows
    that both display as 'unknown'."""
    conn = _seed_conn()
    now = "2026-10-18T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO businesses (
          id, name, industry, state, city, gbp_claim_status,
          lifecycle_status, created_at, updated_at
        ) VALUES ('biz_blank', 'Blank Co', '', '', '', '', 'discovered', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO businesses (
          id, name, industry, state, city, gbp_claim_status,
          lifecycle_status, created_at, updated_at
        ) VALUES ('biz_unknown', 'Unknown Co', 'unknown', 'unknown', 'unknown',
                  'unknown', 'discovered', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_blank', 'biz_blank', 'camp_1', 'draft', '', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_unknown', 'biz_unknown', 'camp_1', 'draft', 'unknown', ?, ?)
        """,
        (now, now),
    )
    conn.commit()

    env = _FakeEnv(conn)
    segments = _body(
        await handle(
            _FakeRequest(headers=_auth_headers(env)), env, "/api/insights/segments", "GET"
        )
    )
    unknown_industry = [row for row in segments["byIndustry"] if row["industry"] == "unknown"]
    unknown_gbp = [row for row in segments["byGbp"] if row["gbp_claim_status"] == "unknown"]
    unknown_geo = [
        row
        for row in segments["byGeo"]
        if row["state"] == "unknown" and row["city"] == "unknown"
    ]
    assert len(unknown_industry) == 2
    assert sorted(row["leads"] for row in unknown_industry) == [1, 1]
    assert len(unknown_gbp) == 2
    assert sorted(row["leads"] for row in unknown_gbp) == [1, 2]
    assert len(unknown_geo) == 2
    assert sorted(row["leads"] for row in unknown_geo) == [1, 1]

    angles = _body(
        await handle(
            _FakeRequest(headers=_auth_headers(env)), env, "/api/insights/angles", "GET"
        )
    )
    unknown_angles = [row for row in angles["angles"] if row["angle"] == "unknown"]
    assert len(unknown_angles) == 2
    assert sorted(row["dossiers"] for row in unknown_angles) == [1, 1]


@pytest.mark.asyncio
async def test_digest_shape():
    env = _FakeEnv(_seed_conn())
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/digest", "GET")
    body = _body(response)
    assert response.status == 200
    assert "generatedAt" in body
    assert "funnel" in body
    assert "segments" in body
    assert "angles" in body
    assert "costs" in body
    assert isinstance(body["learnings"], list)
    assert body["learnings"][0] == "3 qualified leads so far."
    assert "atlasFeedbackHint" in body
    hint = str(body["atlasFeedbackHint"])
    joined = " ".join(body["learnings"]) + " " + hint
    assert "Atlas" not in joined
    assert "ICP" not in joined
    assert "ManyReach" not in joined
    assert "handoff" not in joined.lower()
    assert "dossier" not in joined.lower()
    assert "Paste learnings" not in joined
    assert "workspaceId" not in body


@pytest.mark.asyncio
async def test_qualified_leads_follow_stage_not_contact_found():
    from neocortex.scout.lifecycle import is_qualified_stage

    assert is_qualified_stage("qualified")
    assert is_qualified_stage("outreach_ready")
    assert is_qualified_stage("won")
    assert not is_qualified_stage("contact_found")
    assert not is_qualified_stage("discovered")

    conn = _seed_conn()
    now = "2026-10-18T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO businesses (
          id, name, industry, state, city, gbp_claim_status,
          lifecycle_status, created_at, updated_at
        ) VALUES ('biz_cf', 'Contact Only', 'hvac', 'TX', 'Dallas', 'claimed',
                  'contact_found', ?, ?)
        """,
        (now, now),
    )
    conn.commit()

    env = _FakeEnv(conn)
    costs = _body(
        await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/costs", "GET")
    )
    digest = _body(
        await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/insights/digest", "GET")
    )
    assert costs["qualifiedLeads"] == 3
    assert digest["learnings"][0] == "3 qualified leads so far."
