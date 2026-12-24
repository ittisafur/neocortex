"""Tests for Atlas→Scout ICP import (`create_campaign_from_icp` +
`POST /api/campaigns/from-icp`).

Uses real migration SQL 0001/0002/0003 against in-memory sqlite (same
FakeD1/FakeRawD1Binding pattern as other scout tests, but with 0002
loaded so the `icps` / `company_profiles` tables exist).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding
from neocortex.scout.icp_import import create_campaign_from_icp

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_ROOT = Path(__file__).resolve().parents[2]
_MIGRATIONS = (
    _ROOT / "infra" / "migrations" / "0001_init.sql",
    _ROOT / "infra" / "migrations" / "0002_atlas.sql",
    _ROOT / "infra" / "migrations" / "0003_scout.sql",
    _ROOT / "infra" / "migrations" / "0006_fk_indexes.sql",
    _ROOT / "infra" / "migrations" / "0007_rbac_demo.sql",
    _ROOT / "infra" / "migrations" / "0013_profile_kind.sql",
)


def _new_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for path in _MIGRATIONS:
        conn.executescript(path.read_text())
    conn.commit()
    return conn


def _seed_icp(
    conn: sqlite3.Connection,
    *,
    icp_id: str = "icp_approved_1",
    status: str = "approved",
    title: str = "Texas HVAC ICP",
    prompt: str = "Find HVAC shops that need booking",
    icp: dict | None = None,
    profile_id: str = "prof_1",
) -> None:
    now = "2026-10-18T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO company_profiles (id, name, created_at, updated_at)
        VALUES (?, 'Acme HVAC', ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (profile_id, now, now),
    )
    body = icp or {
        "target_industries": ["hvac", "plumbing"],
        "geographies": [
            {"country": "US", "state": "TX", "city": "Austin"},
            {"country": "US", "state": "TX", "city": "Dallas"},
        ],
        "pain_hypotheses": ["No online booking", "Missed calls"],
        "discovery_hints": {
            "industries": ["hvac"],
            "max_results_per_campaign": 25,
        },
    }
    conn.execute(
        """
        INSERT INTO icps (
          id, profile_id, version, status, title, prompt, icp_json,
          approved_at, created_at, updated_at
        ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            icp_id,
            profile_id,
            status,
            title,
            prompt,
            json.dumps(body),
            now if status == "approved" else "",
            now,
            now,
        ),
    )
    conn.commit()


class _FakeRequest:
    def __init__(self, body: Any = None, headers: dict | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class _FakeEnv:
    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or _new_conn()
        self.DB = FakeRawD1Binding(self._conn)
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


# ---------------------------------------------------------------------------
# create_campaign_from_icp
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_campaign_from_approved_icp_maps_fields():
    conn = _new_conn()
    _seed_icp(conn)
    env = _FakeEnv(conn)

    campaign = await create_campaign_from_icp(env, "icp_approved_1")

    assert campaign["id"].startswith("camp_")
    assert campaign["status"] == "draft"
    assert campaign["name"] == "Texas HVAC ICP — hvac"
    assert campaign["industry"] == "hvac"
    assert campaign["geography"]["country"] == "US"
    assert campaign["geography"]["states"] == ["TX"]
    assert set(campaign["geography"]["cities"]) == {"Austin", "Dallas"}
    assert campaign["filters"]["max_results"] == 25
    assert campaign["atlas_icp_id"] == "icp_approved_1"
    assert campaign["atlas_profile_id"] == "prof_1"
    assert campaign["atlas_icp_json"]["target_industries"] == ["hvac", "plumbing"]
    assert "Find HVAC shops" in campaign["description"]
    assert "Pains:" not in campaign["description"]
    assert "No online booking" not in campaign["description"]


@pytest.mark.asyncio
async def test_create_campaign_name_override():
    conn = _new_conn()
    _seed_icp(conn)
    env = _FakeEnv(conn)

    campaign = await create_campaign_from_icp(
        env, "icp_approved_1", name="Custom Campaign Name"
    )
    assert campaign["name"] == "Custom Campaign Name"


@pytest.mark.asyncio
async def test_create_campaign_rejects_draft_without_flag():
    conn = _new_conn()
    _seed_icp(conn, icp_id="icp_draft_1", status="draft")
    env = _FakeEnv(conn)

    with pytest.raises(ValueError, match="approved"):
        await create_campaign_from_icp(env, "icp_draft_1")


@pytest.mark.asyncio
async def test_create_campaign_allows_draft_with_flag():
    conn = _new_conn()
    _seed_icp(conn, icp_id="icp_draft_1", status="draft")
    env = _FakeEnv(conn)

    campaign = await create_campaign_from_icp(
        env, "icp_draft_1", allow_draft=True, name="Draft Import"
    )
    assert campaign["atlas_icp_id"] == "icp_draft_1"
    assert campaign["name"] == "Draft Import"


@pytest.mark.asyncio
async def test_create_campaign_missing_icp():
    env = _FakeEnv(_new_conn())
    with pytest.raises(ValueError, match="not found"):
        await create_campaign_from_icp(env, "icp_missing")


@pytest.mark.asyncio
async def test_create_campaign_defaults_industry_when_icp_empty():
    conn = _new_conn()
    _seed_icp(conn, icp={"geographies": [{"country": "CA"}]})
    env = _FakeEnv(conn)

    campaign = await create_campaign_from_icp(env, "icp_approved_1")
    assert campaign["industry"] == "Local Services"
    assert campaign["geography"]["country"] == "CA"
    assert campaign["filters"]["max_results"] == 40


@pytest.mark.asyncio
async def test_create_campaign_via_fake_d1_repo_path():
    """Same mapping path but through FakeD1 (wrapper-level) to confirm
    IcpsRepo/CampaignsRepo work against the three-migration schema."""
    conn = _new_conn()
    _seed_icp(conn)
    # FakeD1 takes the same conn; create_campaign_from_icp needs env.DB as
    # a raw binding, so this test only verifies seed + FakeD1 reads.
    db = FakeD1(conn)
    from neocortex.db.repos.icps import IcpsRepo

    row = await IcpsRepo(db).get("icp_approved_1")
    assert row is not None
    assert row["status"] == "approved"
    assert row["icp"]["discovery_hints"]["max_results_per_campaign"] == 25


# ---------------------------------------------------------------------------
# HTTP: POST /api/campaigns/from-icp
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = _FakeEnv()
    # Full-app dispatch: unauthenticated POSTs are 401; GET from-icp is not
    # an ICP-import route (campaign GET), so it is 401 without a session.
    post_campaigns = await handle(_FakeRequest(), env, "/api/campaigns", "POST")
    assert post_campaigns.status == 401
    get_from_icp = await handle(_FakeRequest(), env, "/api/campaigns/from-icp", "GET")
    assert get_from_icp.status == 401


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    resp = await handle(_FakeRequest(body={}), env, "/api/campaigns/from-icp", "POST")
    assert resp.status == 401


@pytest.mark.asyncio
async def test_route_creates_campaign_from_icp():
    conn = _new_conn()
    _seed_icp(conn)
    env = _FakeEnv(conn)

    resp = await handle(
        _FakeRequest(body={"icp_id": "icp_approved_1", "name": "From Route"}, headers=_auth_headers(env)),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp is not None
    assert resp.status == 201
    body = json.loads(resp.body)
    assert body["ok"] is True
    assert body["campaign"]["name"] == "From Route"
    assert body["campaign"]["atlas_icp_id"] == "icp_approved_1"


@pytest.mark.asyncio
async def test_route_rejects_missing_icp_id():
    env = _FakeEnv()
    resp = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)), env, "/api/campaigns/from-icp", "POST"
    )
    assert resp.status == 400
    assert "icp_id" in json.loads(resp.body)["error"]


@pytest.mark.asyncio
async def test_route_rejects_unapproved_icp():
    conn = _new_conn()
    _seed_icp(conn, icp_id="icp_draft_1", status="draft")
    env = _FakeEnv(conn)

    resp = await handle(
        _FakeRequest(body={"icp_id": "icp_draft_1"}, headers=_auth_headers(env)),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 400
    assert "approved" in json.loads(resp.body)["error"].lower()


@pytest.mark.asyncio
async def test_route_allow_draft_flag():
    conn = _new_conn()
    _seed_icp(conn, icp_id="icp_draft_1", status="draft")
    env = _FakeEnv(conn)

    resp = await handle(
        _FakeRequest(body={"icp_id": "icp_draft_1", "allow_draft": True}, headers=_auth_headers(env)),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 201
    assert json.loads(resp.body)["campaign"]["atlas_icp_id"] == "icp_draft_1"


@pytest.mark.asyncio
async def test_from_icp_wins_over_generic_campaign_post():
    conn = _new_conn()
    _seed_icp(conn)
    env = _FakeEnv(conn)
    resp = await handle(
        _FakeRequest(
            body={"icp_id": "icp_approved_1", "name": "From ICP Route"},
            headers=_auth_headers(env),
        ),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 201
    assert json.loads(resp.body)["campaign"]["name"] == "From ICP Route"
