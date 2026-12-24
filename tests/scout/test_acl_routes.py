"""Tests for desk ACL: campaign/business isolation via viewer_scope."""

from __future__ import annotations

import json
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.auth.password import hash_password
from neocortex.auth.roles import SUPERADMIN_EMAIL
from neocortex.auth.sessions import new_expiry
from neocortex.db.d1 import D1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.scout.routes import handle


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


async def _session_cookie(env: _FakeEnv, *, user_id: str, email: str, role: str) -> str:
    db = D1(env.DB)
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
    await SessionsRepo(D1(env.DB)).create(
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
