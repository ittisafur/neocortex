"""HTTP error shape and demo-limit order for campaign industries."""

from __future__ import annotations

import json

import pytest

from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.session import Database
from support import call
from test_demo_read_only import FakeEnv, FakeRequest, _cookie, _session

INDUSTRIES_ERROR = "industries must be a list of 1-5 names (1-120 chars each)"


def _auth(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_create_campaign_bad_industries_keep_ok_error_shape():
    env = FakeEnv()
    resp = await call(
        FakeRequest(
            headers=_auth(env),
            body={
                "name": "X",
                "industries": "Dentist",
                "geography": {"country": "US"},
            },
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    assert resp.status == 400
    assert json.loads(resp.body) == {"ok": False, "error": INDUSTRIES_ERROR}


@pytest.mark.asyncio
async def test_create_campaign_validates_industries_before_demo_limit():
    from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT

    env = FakeEnv()
    token = "demo-sess"
    await _session(env, user_id="demo1", role="demo", token=token)
    campaigns = CampaignsRepo(Database(env.DB))
    for i in range(DEMO_CAMPAIGN_DAILY_LIMIT):
        await campaigns.create(
            name=f"Existing {i}",
            industry="plumbing",
            geography={"country": "US"},
            filters={},
            created_by_user_id="demo1",
        )
    resp = await call(
        FakeRequest(
            headers=_cookie(token),
            body={
                "name": "Bad niches",
                "industries": [],
                "geography": {"country": "US"},
            },
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    assert resp.status == 400
    assert json.loads(resp.body)["error"] == INDUSTRIES_ERROR
