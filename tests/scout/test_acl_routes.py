"""Tests for desk ACL: campaign/business isolation via viewer_scope."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.auth.password import hash_password
from neocortex.auth.roles import SUPERADMIN_EMAIL
from neocortex.auth.sessions import new_expiry
from neocortex.db.session import Database
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle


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
        self.DB = FakeRawD1Binding(conn or _new_sqlite_conn())
        self.AGENT_API_TOKEN = "test-agent-token"
        self.DISCOVERY_WORKFLOW = None
        self.RESEARCH_WORKFLOW = None
        self.ANALYZE_WORKFLOW = None
        self.ENRICH_WORKFLOW = None
        self.DOSSIER_WORKFLOW = None
        self.LEAD_BRIEF = None


async def _session_cookie(env: _FakeEnv, *, user_id: str, email: str, role: str) -> str:
    db = Database(env.DB)
    await UsersRepo(db).create(
        id=user_id,
        email=email,
        name=email,
        password_hash=await hash_password("x"),
        role=role,
    )
    token = f"sess-{user_id}"
    await SessionsRepo(db).create(
        user_id=user_id,
        token=token,
        expires_at=new_expiry(),
    )
    return token


@pytest.mark.asyncio
async def test_campaign_list_scoped_to_owner():
    env = _FakeEnv()
    token_a = await _session_cookie(
        env, user_id="user_a", email="a@example.com", role="operator"
    )
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="demo"
    )
    camps = CampaignsRepo(FakeD1(env.DB._conn))
    mine = await camps.create(
        name="A camp",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    await camps.create(
        name="B camp",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )

    resp_a = await handle(
        _FakeRequest(headers={"cookie": f"session={token_a}"}),
        env,
        "/api/campaigns",
        "GET",
    )
    body_a = json.loads(resp_a.body)
    assert resp_a.status == 200
    assert [c["id"] for c in body_a["campaigns"]] == [mine["id"]]

    resp_b = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        "/api/campaigns",
        "GET",
    )
    body_b = json.loads(resp_b.body)
    assert len(body_b["campaigns"]) == 1
    assert body_b["campaigns"][0]["created_by_user_id"] == "user_b"


@pytest.mark.asyncio
async def test_campaign_get_forbidden_for_other_user():
    env = _FakeEnv()
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="operator"
    )
    camps = CampaignsRepo(FakeD1(env.DB._conn))
    camp = await camps.create(
        name="A only",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        f"/api/campaigns/{camp['id']}",
        "GET",
    )
    assert resp.status == 404


@pytest.mark.asyncio
async def test_superadmin_sees_all_campaigns():
    env = _FakeEnv()
    token = await _session_cookie(
        env, user_id="sa1", email="owner@example.com", role="superadmin"
    )
    camps = CampaignsRepo(FakeD1(env.DB._conn))
    await camps.create(
        name="A",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    await camps.create(
        name="B",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token}"}),
        env,
        "/api/campaigns",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    assert len(body["campaigns"]) == 2


@pytest.mark.asyncio
async def test_machine_bearer_sees_all_campaigns():
    env = _FakeEnv()
    camps = CampaignsRepo(FakeD1(env.DB._conn))
    await camps.create(
        name="A",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    await camps.create(
        name="B",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )
    resp = await handle(
        _FakeRequest(headers={"authorization": f"Bearer {env.AGENT_API_TOKEN}"}),
        env,
        "/api/campaigns",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    assert len(body["campaigns"]) == 2


@pytest.mark.asyncio
async def test_business_list_scoped_via_campaign_owner():
    env = _FakeEnv()
    token_a = await _session_cookie(
        env, user_id="user_a", email="a@example.com", role="operator"
    )
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="operator"
    )
    db = FakeD1(env.DB._conn)
    camps = CampaignsRepo(db)
    biz = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)

    camp_a = await camps.create(
        name="A",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    camp_b = await camps.create(
        name="B",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )
    biz_a = await biz.create(name="Biz A", industry="plumbing")
    biz_b = await biz.create(name="Biz B", industry="plumbing")
    await leads.attach(campaign_id=camp_a["id"], business_id=biz_a["id"])
    await leads.attach(campaign_id=camp_b["id"], business_id=biz_b["id"])

    resp_a = await handle(
        _FakeRequest(headers={"cookie": f"session={token_a}"}),
        env,
        "/api/businesses",
        "GET",
    )
    body_a = json.loads(resp_a.body)
    assert [i["id"] for i in body_a["items"]] == [biz_a["id"]]

    resp_b = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        f"/api/businesses/{biz_a['id']}",
        "GET",
    )
    assert resp_b.status == 404


@pytest.mark.asyncio
async def test_reserved_email_without_superadmin_role_is_scoped():
    """Regression: a look-alike of SUPERADMIN_EMAIL created before email
    normalization (mixed case, stored verbatim) used to be unrestricted via the
    email match. Authorization now reads the stored role only."""
    env = _FakeEnv()
    conn = env.DB._conn
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "evil",
            SUPERADMIN_EMAIL.upper(),
            "Evil",
            await hash_password("x"),
            "admin",
            "2026-01-01T00:00:00+00:00",
            "2026-01-01T00:00:00+00:00",
        ),
    )
    conn.commit()
    await SessionsRepo(Database(env.DB)).create(
        user_id="evil", token="sess-evil", expires_at=new_expiry()
    )
    camps = CampaignsRepo(FakeD1(conn))
    await camps.create(
        name="Someone else's",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    resp = await handle(
        _FakeRequest(headers={"cookie": "session=sess-evil"}),
        env,
        "/api/campaigns",
        "GET",
    )
    assert resp.status == 200
    assert json.loads(resp.body)["campaigns"] == []


@pytest.mark.asyncio
async def test_cross_user_cannot_write_another_owners_campaign_or_business():
    env = _FakeEnv()
    env.DISCOVERY_WORKFLOW = None
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="operator"
    )
    db = FakeD1(env.DB._conn)
    camps = CampaignsRepo(db)
    biz = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)
    camp = await camps.create(
        name="A only",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    business = await biz.create(name="A biz", website_url="https://a.example")
    await leads.attach(campaign_id=camp["id"], business_id=business["id"])
    headers = {"cookie": f"session={token_b}"}

    discover = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/campaigns/{camp['id']}/discover",
        "POST",
    )
    assert discover.status == 404

    research = await handle(
        _FakeRequest(headers=headers),
        env,
        f"/api/campaigns/{camp['id']}/research",
        "POST",
    )
    assert research.status == 404

    enrich = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{business['id']}/enrich",
        "POST",
    )
    assert enrich.status == 404

    handoff = await handle(
        _FakeRequest(body={}, headers=headers),
        env,
        f"/api/businesses/{business['id']}/handoff",
        "POST",
    )
    assert handoff.status == 404

    still = await camps.get(camp["id"])
    assert still["status"] == "draft"
    assert still["created_by_user_id"] == "user_a"


_VOICE = Path(__file__).resolve().parents[2] / "infra" / "migrations" / "0005_voice.sql"
_COMPLIANCE = (
    Path(__file__).resolve().parents[2] / "infra" / "migrations" / "0016_call_compliance.sql"
)
_NOT_FOUND = {"ok": False, "error": "not found"}

_ID_ROUTES = (
    ("GET", "/api/campaigns/{camp_id}", None),
    ("POST", "/api/campaigns/{camp_id}/discover", {}),
    ("POST", "/api/campaigns/{camp_id}/research", None),
    ("GET", "/api/businesses/{biz_id}", None),
    ("GET", "/api/businesses/{biz_id}/research", None),
    ("POST", "/api/businesses/{biz_id}/research", {}),
    ("POST", "/api/businesses/{biz_id}/analyze", {}),
    ("GET", "/api/businesses/{biz_id}/enrich", None),
    ("POST", "/api/businesses/{biz_id}/enrich", {}),
    ("GET", "/api/businesses/{biz_id}/enrichment", None),
    ("GET", "/api/businesses/{biz_id}/contacts", None),
    ("GET", "/api/businesses/{biz_id}/dossier", None),
    ("POST", "/api/businesses/{biz_id}/dossier", {}),
    ("GET", "/api/businesses/{biz_id}/score", None),
    ("GET", "/api/businesses/{biz_id}/opportunities", None),
    ("GET", "/api/businesses/{biz_id}/pain-points", None),
    ("POST", "/api/businesses/{biz_id}/handoff", {}),
    ("GET", "/api/businesses/{biz_id}/brief", None),
    ("POST", "/api/businesses/{biz_id}/brief", {}),
    ("POST", "/api/businesses/{biz_id}/pitch", {"angle_id": "a1"}),
)


class _FakeWorkflowBinding:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def create(self, params: dict | None = None) -> Any:
        self.calls.append(params)
        return type("Inst", (), {"id": f"wf-{len(self.calls)}"})()


def _acl_conn():
    conn = _new_sqlite_conn()
    conn.executescript(_VOICE.read_text())
    conn.executescript(_COMPLIANCE.read_text())
    conn.commit()
    return conn


async def _seed_owned_lead(env: _FakeEnv) -> tuple[str, dict, dict]:
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="operator"
    )
    db = FakeD1(env.DB._conn)
    camp = await CampaignsRepo(db).create(
        name="A only",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    business = await BusinessesRepo(db).create(
        name="A biz",
        website_url="https://a.example",
        phone="+15125550100",
        country="US",
        industry="plumbing",
        state="TX",
    )
    await CampaignLeadsRepo(db).attach(campaign_id=camp["id"], business_id=business["id"])
    return token_b, camp, business


def _job_count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])


def _task_count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM call_tasks").fetchone()[0])


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", _ID_ROUTES)
async def test_cross_user_id_routes_hide_another_owners_rows(method, path, body):
    env = _FakeEnv(_acl_conn())
    env.DISCOVERY_WORKFLOW = _FakeWorkflowBinding()
    env.RESEARCH_WORKFLOW = _FakeWorkflowBinding()
    env.ANALYZE_WORKFLOW = _FakeWorkflowBinding()
    env.ENRICH_WORKFLOW = _FakeWorkflowBinding()
    env.DOSSIER_WORKFLOW = _FakeWorkflowBinding()
    env.LEAD_BRIEF = _FakeWorkflowBinding()
    token_b, camp, business = await _seed_owned_lead(env)
    jobs_before = _job_count(env.DB._conn)
    tasks_before = _task_count(env.DB._conn)

    resp = await handle(
        _FakeRequest(body=body, headers={"cookie": f"session={token_b}"}),
        env,
        path.format(camp_id=camp["id"], biz_id=business["id"]),
        method,
    )
    assert resp.status == 404
    assert json.loads(resp.body) == _NOT_FOUND
    assert _job_count(env.DB._conn) == jobs_before
    assert _task_count(env.DB._conn) == tasks_before
    assert env.DISCOVERY_WORKFLOW.calls == []
    assert env.RESEARCH_WORKFLOW.calls == []
    assert env.ANALYZE_WORKFLOW.calls == []
    assert env.ENRICH_WORKFLOW.calls == []
    assert env.DOSSIER_WORKFLOW.calls == []
    assert env.LEAD_BRIEF.calls == []
    still = await CampaignsRepo(FakeD1(env.DB._conn)).get(camp["id"])
    assert still["created_by_user_id"] == "user_a"
    assert still["status"] == "draft"


@pytest.mark.asyncio
async def test_cross_user_list_routes_hide_another_owners_rows():
    env = _FakeEnv(_acl_conn())
    token_b, camp, business = await _seed_owned_lead(env)
    db = FakeD1(env.DB._conn)
    camp_b = await CampaignsRepo(db).create(
        name="B camp",
        industry="hvac",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )
    shared = await BusinessesRepo(db).create(
        name="Shared biz",
        website_url="https://shared.example",
        country="US",
        industry="hvac",
        state="CA",
    )
    await CampaignLeadsRepo(db).attach(campaign_id=camp["id"], business_id=shared["id"])
    await CampaignLeadsRepo(db).attach(campaign_id=camp_b["id"], business_id=shared["id"])
    headers = {"cookie": f"session={token_b}"}

    campaigns = await handle(_FakeRequest(headers=headers), env, "/api/campaigns", "GET")
    assert campaigns.status == 200
    assert [row["id"] for row in json.loads(campaigns.body)["campaigns"]] == [camp_b["id"]]

    businesses = await handle(_FakeRequest(headers=headers), env, "/api/businesses", "GET")
    body = json.loads(businesses.body)
    assert businesses.status == 200
    assert [item["id"] for item in body["items"]] == [shared["id"]]
    assert body["total"] == 1
    assert business["id"] not in {item["id"] for item in body["items"]}

    filtered = await handle(
        _FakeRequest(url=f"/api/businesses?campaign_id={camp['id']}", headers=headers),
        env,
        "/api/businesses",
        "GET",
    )
    filtered_body = json.loads(filtered.body)
    assert filtered.status == 200
    # Shared lead is visible to B, but not through A's campaign id.
    assert filtered_body == {"ok": True, "items": [], "total": 0}

    facets = await handle(
        _FakeRequest(headers=headers), env, "/api/businesses/facets", "GET"
    )
    facets_body = json.loads(facets.body)
    assert facets.status == 200
    assert facets_body["countries"] == [{"country": "US", "count": 1}]
    assert facets_body["states"] == {"US": [{"state": "CA", "count": 1}]}


async def _seed_two_owner_insights(env: _FakeEnv) -> str:
    token_b = await _session_cookie(
        env, user_id="user_b", email="b@example.com", role="operator"
    )
    await _session_cookie(env, user_id="user_a", email="a@example.com", role="operator")
    db = FakeD1(env.DB._conn)
    camps = CampaignsRepo(db)
    biz = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)
    camp_a = await camps.create(
        name="A",
        industry="plumbing",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_a",
    )
    camp_b = await camps.create(
        name="B",
        industry="hvac",
        geography={"country": "US"},
        filters={},
        created_by_user_id="user_b",
    )
    biz_a = await biz.create(
        name="A Co",
        industry="plumbing",
        country="US",
        state="TX",
        city="Austin",
        website_url="https://a.example",
    )
    biz_b = await biz.create(
        name="B Co",
        industry="hvac",
        country="US",
        state="CA",
        city="LA",
        website_url="https://b.example",
    )
    await leads.attach(campaign_id=camp_a["id"], business_id=biz_a["id"])
    await leads.attach(campaign_id=camp_b["id"], business_id=biz_b["id"])
    await biz.set_lifecycle_status(biz_a["id"], "qualified")
    await biz.set_lifecycle_status(biz_b["id"], "won")
    now = "2026-10-18T00:00:00+00:00"
    conn = env.DB._conn
    conn.execute(
        "INSERT INTO lead_scores (id, business_id, overall_score, scored_at) "
        "VALUES ('ls_a', ?, 0.9, ?), ('ls_b', ?, 0.5, ?)",
        (biz_a["id"], now, biz_b["id"], now),
    )
    conn.execute(
        """
        INSERT INTO lead_dossiers (
          id, business_id, campaign_id, status, angle, created_at, updated_at
        ) VALUES ('dos_a', ?, ?, 'draft', 'a_angle', ?, ?),
                 ('dos_b', ?, ?, 'draft', 'b_angle', ?, ?)
        """,
        (biz_a["id"], camp_a["id"], now, now, biz_b["id"], camp_b["id"], now, now),
    )
    conn.commit()
    env._camp_a = camp_a  # type: ignore[attr-defined]
    return token_b


@pytest.mark.asyncio
async def test_insights_funnel_is_scoped_to_owner():
    env = _FakeEnv(_acl_conn())
    token_b = await _seed_two_owner_insights(env)
    headers = {"cookie": f"session={token_b}"}

    funnel = await handle(
        _FakeRequest(headers=headers), env, "/api/insights/funnel", "GET"
    )
    body = json.loads(funnel.body)
    assert funnel.status == 200
    stages = {row["stage"]: row["count"] for row in body["lifecycle"]}
    assert stages == {"won": 1}

    db = FakeD1(env.DB._conn)
    camp_b = await CampaignsRepo(db).list(created_by_user_id="user_b")
    shared = await BusinessesRepo(db).create(name="Shared", industry="hvac")
    await CampaignLeadsRepo(db).attach(
        campaign_id=env._camp_a["id"], business_id=shared["id"]
    )
    await CampaignLeadsRepo(db).attach(
        campaign_id=camp_b[0]["id"], business_id=shared["id"]
    )
    await BusinessesRepo(db).set_lifecycle_status(shared["id"], "discovered")

    other = await handle(
        _FakeRequest(
            url=f"/api/insights/funnel?campaignId={env._camp_a['id']}",
            headers=headers,
        ),
        env,
        "/api/insights/funnel",
        "GET",
    )
    # Shared lead is on B's campaign too; A's campaignId must still hide it.
    assert json.loads(other.body) == {
        "lifecycle": [],
        "handoffs": [],
        "campaignId": env._camp_a["id"],
    }


@pytest.mark.asyncio
async def test_insights_segments_are_scoped_to_owner():
    env = _FakeEnv(_acl_conn())
    token_b = await _seed_two_owner_insights(env)
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        "/api/insights/segments",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    assert [(row["industry"], row["leads"]) for row in body["byIndustry"]] == [("hvac", 1)]
    assert [(row["state"], row["city"], row["leads"]) for row in body["byGeo"]] == [
        ("CA", "LA", 1)
    ]
    assert [(row["gbp_claim_status"], row["leads"]) for row in body["byGbp"]] == [
        ("unknown", 1)
    ]
    assert [(row["score_band"], row["leads"]) for row in body["byScore"]] == [
        ("0.4-0.6", 1)
    ]


@pytest.mark.asyncio
async def test_insights_angles_are_scoped_to_owner():
    env = _FakeEnv(_acl_conn())
    token_b = await _seed_two_owner_insights(env)
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        "/api/insights/angles",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    assert [row["angle"] for row in body["angles"]] == ["b_angle"]


@pytest.mark.asyncio
async def test_insights_costs_are_scoped_to_owner():
    env = _FakeEnv(_acl_conn())
    token_b = await _seed_two_owner_insights(env)
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        "/api/insights/costs",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    assert body["qualifiedLeads"] == 1


@pytest.mark.asyncio
async def test_insights_digest_is_scoped_to_owner():
    env = _FakeEnv(_acl_conn())
    token_b = await _seed_two_owner_insights(env)
    resp = await handle(
        _FakeRequest(headers={"cookie": f"session={token_b}"}),
        env,
        "/api/insights/digest",
        "GET",
    )
    body = json.loads(resp.body)
    assert resp.status == 200
    stages = {row["stage"]: row["count"] for row in body["funnel"]["lifecycle"]}
    assert stages == {"won": 1}
    assert [row["industry"] for row in body["segments"]["byIndustry"]] == ["hvac"]
    assert [row["angle"] for row in body["angles"]["angles"]] == ["b_angle"]
    assert body["costs"]["qualifiedLeads"] == 1
    assert body["learnings"][0] == "1 qualified lead so far."
