"""Tests for `neocortex.scout.routes.handle()` dispatch logic.

Mirrors `tests/jobs/test_routes.py`'s fake-binding style: `env.DB` is
`FakeRawD1Binding` (see `tests/scout/conftest.py`), and
`DISCOVERY_WORKFLOW`/`RESEARCH_WORKFLOW` are fake Workflow bindings whose
`.create()` returns a fake instance with `.id`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle


class _FakeWorkflowInstance:
    def __init__(self, instance_id: str) -> None:
        self.id = instance_id


class _FakeWorkflowBinding:
    def __init__(self) -> None:
        self._next = 0

    async def create(self, params: dict | None = None) -> _FakeWorkflowInstance:
        self._next += 1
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
        self.DISCOVERY_WORKFLOW = _FakeWorkflowBinding()
        self.RESEARCH_WORKFLOW = _FakeWorkflowBinding()
        self.ANALYZE_WORKFLOW = _FakeWorkflowBinding()
        self.ENRICH_WORKFLOW = _FakeWorkflowBinding()
        self.DOSSIER_WORKFLOW = _FakeWorkflowBinding()
        self.LEAD_BRIEF = _FakeWorkflowBinding()
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = _FakeEnv()
    response = await handle(_FakeRequest(), env, "/api/other/thing", "GET")
    assert response.status == 404
    assert json.loads(response.body) == {"error": "not found", "path": "/api/other/thing"}


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    response = await handle(_FakeRequest(), env, "/api/campaigns", "GET")
    assert response.status == 401


@pytest.mark.asyncio
async def test_list_campaigns_empty():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/campaigns", "GET")
    body = json.loads(response.body)
    assert response.status == 200
    assert body == {"ok": True, "campaigns": []}


@pytest.mark.asyncio
async def test_list_campaigns_respects_limit():
    env = _FakeEnv()
    repo = CampaignsRepo(FakeD1(env.DB._conn))
    for i in range(5):
        await repo.create(
            name=f"Campaign {i}",
            industry="plumbing",
            geography={"country": "US", "states": ["TX"], "cities": []},
            filters={},
        )
    response = await handle(
        _FakeRequest(url="https://example.test/api/campaigns?limit=2", headers=_auth_headers(env)),
        env,
        "/api/campaigns",
        "GET",
    )
    body = json.loads(response.body)
    assert response.status == 200
    assert body["ok"] is True
    assert len(body["campaigns"]) == 2


@pytest.mark.asyncio
async def test_create_campaign_happy_path():
    env = _FakeEnv()
    body = {
        "name": "Plumbers in Texas",
        "industry": "plumbing",
        "geography": {"country": "US", "states": ["TX"]},
    }
    response = await handle(_FakeRequest(body=body, headers=_auth_headers(env)), env, "/api/campaigns", "POST")

    assert response.status == 201
    parsed = json.loads(response.body)
    assert parsed["ok"] is True
    assert parsed["campaign"]["name"] == "Plumbers in Texas"
    assert parsed["campaign"]["filters"]["max_results"] == 40
    assert parsed["campaign"]["status"] == "draft"
    assert parsed["campaign"].get("created_by_user_id", "") == ""


@pytest.mark.asyncio
async def test_demo_user_hits_daily_campaign_limit():
    from neocortex.auth.password import hash_password
    from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT
    from neocortex.auth.sessions import new_expiry
    from neocortex.db.session import Database
    from neocortex.db.repos.sessions import SessionsRepo
    from neocortex.db.repos.users import UsersRepo

    env = _FakeEnv()
    db = Database(env.DB)
    await UsersRepo(db).create(
        id="demo1",
        email="demo@example.com",
        name="Demo",
        password_hash=await hash_password("x"),
        role="demo",
    )
    token = "demo-sess"
    await SessionsRepo(db).create(
        user_id="demo1",
        token=token,
        expires_at=new_expiry(),
    )
    campaigns = CampaignsRepo(FakeD1(env.DB._conn))
    for i in range(DEMO_CAMPAIGN_DAILY_LIMIT):
        await campaigns.create(
            name=f"Existing {i}",
            industry="plumbing",
            geography={"country": "US"},
            filters={},
            created_by_user_id="demo1",
        )

    body = {
        "name": "One too many",
        "industry": "plumbing",
        "geography": {"country": "US", "states": ["TX"]},
    }
    response = await handle(
        _FakeRequest(body=body, headers={"cookie": f"session={token}"}),
        env,
        "/api/campaigns",
        "POST",
    )
    assert response.status == 429
    parsed = json.loads(response.body)
    assert parsed["error"] == "demo_campaign_limit"
    assert parsed["limit"] == DEMO_CAMPAIGN_DAILY_LIMIT


@pytest.mark.asyncio
async def test_create_campaign_rejects_missing_name():
    env = _FakeEnv()
    body = {"industry": "plumbing", "geography": {"country": "US"}}
    response = await handle(_FakeRequest(body=body, headers=_auth_headers(env)), env, "/api/campaigns", "POST")
    assert response.status == 400


@pytest.mark.asyncio
async def test_create_campaign_rejects_missing_geography_country():
    env = _FakeEnv()
    body = {"name": "X", "industry": "plumbing", "geography": {}}
    response = await handle(_FakeRequest(body=body, headers=_auth_headers(env)), env, "/api/campaigns", "POST")
    assert response.status == 400


@pytest.mark.asyncio
async def test_create_campaign_rejects_out_of_range_max_results():
    env = _FakeEnv()
    body = {
        "name": "X",
        "industry": "plumbing",
        "geography": {"country": "US"},
        "filters": {"max_results": 999},
    }
    response = await handle(_FakeRequest(body=body, headers=_auth_headers(env)), env, "/api/campaigns", "POST")
    assert response.status == 400


@pytest.mark.asyncio
async def test_get_campaign_404():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/campaigns/does-not-exist", "GET")
    assert response.status == 404


@pytest.mark.asyncio
async def test_get_campaign_happy_path_includes_stats():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}", "GET")

    assert response.status == 200
    body = json.loads(response.body)
    assert body["campaign"]["id"] == campaign["id"]
    assert "stats" in body
    assert body["stats"]["businesses_discovered"] == 0


@pytest.mark.asyncio
async def test_discover_campaign_404_for_unknown_campaign():
    env = _FakeEnv()
    response = await handle(_FakeRequest(body={}, headers=_auth_headers(env)), env, "/api/campaigns/nope/discover", "POST")
    assert response.status == 404


@pytest.mark.asyncio
async def test_discover_campaign_happy_path_creates_job_and_workflow():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    response = await handle(
        _FakeRequest(body={"max_results": 10}, headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}/discover", "POST"
    )

    assert response.status == 202
    body = json.loads(response.body)
    assert body["ok"] is True
    assert body["job"]["type"] == "discover_campaign"
    assert body["job"]["status"] == "running"
    assert body["job"]["payload"] == {"campaign_id": campaign["id"], "max_results": 10}
    assert env.DISCOVERY_WORKFLOW.last_params == {
        "params": {"campaign_id": campaign["id"], "job_id": body["job"]["id"], "max_results": 10}
    }


@pytest.mark.asyncio
async def test_discover_campaign_returns_existing_active_job_instead_of_creating_another():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    first = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}/discover", "POST"
    )
    first_job_id = json.loads(first.body)["job"]["id"]

    second = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}/discover", "POST"
    )

    assert second.status == 202
    body = json.loads(second.body)
    assert body["job"]["id"] == first_job_id
    assert body["message"] == "discovery already in progress"
    # No second Workflow instance was created.
    assert env.DISCOVERY_WORKFLOW._next == 1


@pytest.mark.asyncio
async def test_discover_campaign_rejects_bad_max_results():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    response = await handle(
        _FakeRequest(body={"max_results": -1}, headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}/discover", "POST"
    )
    assert response.status == 400


@pytest.mark.asyncio
async def test_campaign_research_404_for_unknown_campaign():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/campaigns/nope/research", "POST")
    assert response.status == 404


@pytest.mark.asyncio
async def test_campaign_research_happy_path_runs_inline_no_workflow():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    campaigns = CampaignsRepo(FakeD1(conn))
    campaign = await campaigns.create(
        name="X", industry="plumbing", geography={"country": "US"}, filters={}
    )

    response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/campaigns/{campaign['id']}/research", "POST"
    )

    assert response.status == 202
    body = json.loads(response.body)
    assert body == {"ok": True, "candidates": 0, "researched": 0}


@pytest.mark.asyncio
async def test_list_businesses_empty():
    env = _FakeEnv()
    response = await handle(_FakeRequest(url="/api/businesses", headers=_auth_headers(env)), env, "/api/businesses", "GET")
    body = json.loads(response.body)
    assert body == {"ok": True, "items": [], "total": 0}


@pytest.mark.asyncio
async def test_list_businesses_applies_query_params():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    await businesses.create(name="Acme Plumbing", industry="plumbing")
    await businesses.create(name="Beta Roofing", industry="roofing")

    response = await handle(
        _FakeRequest(url="https://x.test/api/businesses?industry=plumbing", headers=_auth_headers(env)),
        env,
        "/api/businesses",
        "GET",
    )

    body = json.loads(response.body)
    assert body["total"] == 1
    assert body["items"][0]["name"] == "Acme Plumbing"


@pytest.mark.asyncio
async def test_get_business_404():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/businesses/does-not-exist", "GET")
    assert response.status == 404


@pytest.mark.asyncio
async def test_get_business_happy_path_includes_sources():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme")

    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}", "GET")

    assert response.status == 200
    body = json.loads(response.body)
    assert body["business"]["id"] == biz["id"]
    assert body["sources"] == []


@pytest.mark.asyncio
async def test_get_business_research_404_for_unknown_business():
    env = _FakeEnv()
    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, "/api/businesses/nope/research", "GET")
    assert response.status == 404


@pytest.mark.asyncio
async def test_get_business_research_returns_null_when_not_yet_researched():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme")

    response = await handle(_FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/research", "GET")

    assert response.status == 200
    body = json.loads(response.body)
    assert body == {"ok": True, "research": None}


@pytest.mark.asyncio
async def test_post_business_research_404_for_unknown_business():
    env = _FakeEnv()
    response = await handle(_FakeRequest(body={}, headers=_auth_headers(env)), env, "/api/businesses/nope/research", "POST")
    assert response.status == 404


@pytest.mark.asyncio
async def test_post_business_research_happy_path_creates_job_and_workflow():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    response = await handle(
        _FakeRequest(body={"force": True}, headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/research", "POST"
    )

    assert response.status == 202
    body = json.loads(response.body)
    assert body["job"]["type"] == "research_business"
    assert body["job"]["status"] == "running"
    assert body["job"]["payload"] == {"business_id": biz["id"], "force": True}
    assert env.RESEARCH_WORKFLOW.last_params == {
        "params": {"business_id": biz["id"], "force": True, "job_id": body["job"]["id"]}
    }


@pytest.mark.asyncio
async def test_post_business_analyze_creates_job():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example.com")

    response = await handle(
        _FakeRequest(body={"force": False}, headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/analyze", "POST"
    )

    assert response.status == 202
    body = json.loads(response.body)
    assert body["job"]["type"] == "analyze_business"
    assert env.ANALYZE_WORKFLOW.last_params == {
        "params": {"business_id": biz["id"], "force": False, "job_id": body["job"]["id"]}
    }


@pytest.mark.asyncio
async def test_post_business_enrich_requires_domain():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="No Domain")

    response = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/enrich", "POST"
    )
    assert response.status == 400


@pytest.mark.asyncio
async def test_post_business_enrich_creates_job():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(
        name="Acme", domain="acme.example", website_url="https://acme.example"
    )

    response = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/enrich", "POST"
    )
    assert response.status == 202
    body = json.loads(response.body)
    assert body["job"]["type"] == "enrich_business"


@pytest.mark.asyncio
async def test_get_score_contacts_enrichment_dossier():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example")

    score_resp = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/score", "GET"
    )
    assert score_resp.status == 200
    assert json.loads(score_resp.body)["score"] is None

    enrich_resp = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/enrichment", "GET"
    )
    assert enrich_resp.status == 200
    assert json.loads(enrich_resp.body)["enrichment"] is None

    contacts_resp = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/contacts", "GET"
    )
    assert contacts_resp.status == 200
    assert json.loads(contacts_resp.body)["contacts"] == []

    dossier_resp = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/businesses/{biz['id']}/dossier", "GET"
    )
    assert dossier_resp.status == 200
    assert json.loads(dossier_resp.body)["dossier"] is None


@pytest.mark.asyncio
async def test_post_dossier_creates_workflow_job():
    conn = _new_sqlite_conn()
    env = _FakeEnv(conn)
    businesses = BusinessesRepo(FakeD1(conn))
    biz = await businesses.create(name="Acme", website_url="https://acme.example")

    response = await handle(
        _FakeRequest(body={"force": True, "campaign_id": "camp_x"}, headers=_auth_headers(env)),
        env,
        f"/api/businesses/{biz['id']}/dossier",
        "POST",
    )
    assert response.status == 202
    body = json.loads(response.body)
    assert body["job"]["type"] == "generate_dossier"
    assert env.DOSSIER_WORKFLOW.last_params == {
        "params": {"business_id": biz["id"], "force": True, "campaign_id": "camp_x", "job_id": body["job"]["id"]}
    }

