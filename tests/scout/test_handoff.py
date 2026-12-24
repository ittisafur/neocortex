"""Tests for Scout → Voice `handoff_to_voice` and `POST .../handoff`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.scout.handoff import handoff_to_voice

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_ROOT = Path(__file__).resolve().parents[2]
_VOICE_MIGRATION = _ROOT / "infra" / "migrations" / "0005_voice.sql"
_COMPLIANCE_MIGRATION = _ROOT / "infra" / "migrations" / "0016_call_compliance.sql"


def _conn_with_voice():
    """Scout migrations (0001–0004) plus Voice `call_tasks` (0005)."""
    conn = _new_sqlite_conn()
    conn.executescript(_VOICE_MIGRATION.read_text())
    conn.executescript(_COMPLIANCE_MIGRATION.read_text())
    conn.commit()
    return conn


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
    def __init__(self, conn=None, *, company_profile_id: str = "prof_default") -> None:
        self.DB = FakeRawD1Binding(conn or _conn_with_voice())
        self.SALES_AGENT_COMPANY_PROFILE_ID = company_profile_id
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_handoff_creates_call_task_from_contact_and_dossier():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)

    biz = await BusinessesRepo(db).create(
        name="Acme Plumbing",
        phone="",
        industry="plumbing",
    )
    await ContactsRepo(db).insert(
        biz["id"],
        full_name="Ada Owner",
        phone="+15551212",
        is_primary=True,
    )
    await LeadDossiersRepo(db).upsert(
        biz["id"],
        status="ready",
        angle="booking gaps",
        call_opener="Quick question about booking.",
        pain_summary=["no online booking"],
        contact={"fullName": "Ada Owner", "phone": "+15551212"},
        icp_snapshot={"qualification_questions": ["Decision maker?"]},
    )

    # The contact phone is not the business's main line, so it needs consent.
    result = await handoff_to_voice(
        env, business_id=biz["id"], consent_ref="inbound form 2026-12-01"
    )

    assert result["ok"] is True
    task = result["call_task"]
    assert task["status"] == "queued"
    assert task["phone"] == "+15551212"
    assert task["consent_ref"] == "inbound form 2026-12-01"
    assert task["lead_name"] == "Ada Owner"
    assert task["company_name"] == "Acme Plumbing"
    assert task["business_id"] == biz["id"]
    assert task["company_profile_id"] == "prof_default"
    assert task["call_opener"] == "Quick question about booking."
    assert task["messaging_angle"] == "booking gaps"
    assert task["pain_points"] == ["no online booking"]
    assert task["qualification_questions"] == ["Decision maker?"]
    assert task["scout_callback_url"] == ""
    assert task["scout_callback_secret"] == ""
    assert task["scout_handoff_id"] == ""

    listed = await CallTasksRepo(FakeD1(conn)).list()
    assert len(listed) == 1
    assert listed[0]["id"] == task["id"]


@pytest.mark.asyncio
async def test_handoff_falls_back_to_business_phone():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Biz Co", phone="+15559999")

    result = await handoff_to_voice(
        env,
        business_id=biz["id"],
        company_profile_id="prof_explicit",
        call_opener="Hi",
    )

    assert result["ok"] is True
    assert result["call_task"]["phone"] == "+15559999"
    assert result["call_task"]["company_profile_id"] == "prof_explicit"
    assert result["call_task"]["scout_callback_url"] == ""
    assert result["call_task"]["scout_callback_secret"] == ""


@pytest.mark.asyncio
async def test_handoff_rejects_missing_phone():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="No Phone Inc", phone="")

    with pytest.raises(ValueError, match="No phone number"):
        await handoff_to_voice(env, business_id=biz["id"])


@pytest.mark.asyncio
async def test_handoff_rejects_missing_business():
    env = _FakeEnv()
    with pytest.raises(ValueError, match="Business not found"):
        await handoff_to_voice(env, business_id="biz_missing")


@pytest.mark.asyncio
async def test_handoff_rejects_missing_company_profile():
    conn = _conn_with_voice()
    env = _FakeEnv(conn, company_profile_id="")
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="X", phone="+1")

    with pytest.raises(ValueError, match="company_profile_id"):
        await handoff_to_voice(env, business_id=biz["id"])


@pytest.mark.asyncio
async def test_handoff_falls_back_to_first_knowledge_profile():
    conn = _conn_with_voice()
    env = _FakeEnv(conn, company_profile_id="")
    db = Database(env.DB)
    from neocortex.db.repos.profiles import ProfilesRepo

    profile = await ProfilesRepo(db).create(name="Default Co")
    biz = await BusinessesRepo(db).create(name="Lead Co", phone="+15551111")

    result = await handoff_to_voice(env, business_id=biz["id"])

    assert result["ok"] is True
    assert result["call_task"]["company_profile_id"] == profile["id"]

@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    response = await handle(_FakeRequest(body={}), env, "/api/businesses/biz_x/handoff", "POST")
    assert response.status == 401


@pytest.mark.asyncio
async def test_post_handoff_route_treats_invalid_json_as_empty_body():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Route Co", phone="+15550001", country="US"
    )

    response = await handle(
        _FakeRequest(body="{not json", headers=_auth_headers(env)),
        env,
        f"/api/businesses/{biz['id']}/handoff",
        "POST",
    )

    assert response.status == 201
    body = json.loads(response.body)
    assert body["ok"] is True
    assert body["call_task"]["phone"] == "+15550001"


@pytest.mark.asyncio
async def test_post_handoff_route_creates_task():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Route Co", phone="+15550001")

    response = await handle(
        _FakeRequest(body={"call_opener": "Hello from route"}, headers=_auth_headers(env)),
        env,
        f"/api/businesses/{biz['id']}/handoff",
        "POST",
    )

    assert response.status == 201
    body = json.loads(response.body)
    assert body["ok"] is True
    assert body["call_task"]["phone"] == "+15550001"
    assert body["call_task"]["call_opener"] == "Hello from route"
    assert body["call_task"]["scout_callback_url"] == ""
    assert body["call_task"]["scout_callback_secret"] == ""


@pytest.mark.asyncio
async def test_post_handoff_route_404_unknown_business():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)),
        env,
        "/api/businesses/biz_nope/handoff",
        "POST",
    )
    assert response.status == 404


@pytest.mark.asyncio
async def test_post_handoff_route_400_no_phone():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Silent Co", phone="")

    response = await handle(
        _FakeRequest(body={}, headers=_auth_headers(env)),
        env,
        f"/api/businesses/{biz['id']}/handoff",
        "POST",
    )
    assert response.status == 400
    body = json.loads(response.body)
    assert body["ok"] is False
    assert "phone" in body["error"].lower()


@pytest.mark.asyncio
async def test_handoff_refuses_enriched_contact_phone_without_consent():
    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", phone="(512) 555-0100", country="US"
    )
    await ContactsRepo(db).insert(biz["id"], full_name="Ada", phone="+15125559999")

    result = await handoff_to_voice(env, business_id=biz["id"])

    # Falls through to the business main line, not the contact's own number.
    assert result["call_task"]["phone"] == "+15125550100"

    no_main_line = await BusinessesRepo(db).create(name="Beta", phone="", country="US")
    await ContactsRepo(db).insert(no_main_line["id"], full_name="Bo", phone="+15125558888")
    with pytest.raises(ValueError, match="blocked by compliance gate"):
        await handoff_to_voice(env, business_id=no_main_line["id"])
    assert len(await CallTasksRepo(FakeD1(conn)).list()) == 1


@pytest.mark.asyncio
async def test_handoff_blocks_suppressed_and_eu_numbers():
    from neocortex.db.repos.suppressions import SuppressionsRepo

    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)

    us = await BusinessesRepo(db).create(name="US Co", phone="(512) 555-0100", country="US")
    await SuppressionsRepo(db).add("phone", "+15125550100", reason="asked not to call")
    with pytest.raises(ValueError, match="suppression list"):
        await handoff_to_voice(env, business_id=us["id"], consent_ref="form")

    de = await BusinessesRepo(db).create(name="DE GmbH", phone="030 1234567", country="DE")
    with pytest.raises(ValueError, match="EU numbers need documented consent"):
        await handoff_to_voice(env, business_id=de["id"])
    ok = await handoff_to_voice(env, business_id=de["id"], consent_ref="opt-in 2026-11-30")
    assert ok["call_task"]["phone"] == "+49301234567"


@pytest.mark.asyncio
async def test_consent_for_one_number_never_covers_another():
    from neocortex.db.repos.suppressions import SuppressionsRepo

    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Co", phone="", country="US")
    await ContactsRepo(db).insert(biz["id"], full_name="Bo", phone="+15125558888")
    await SuppressionsRepo(db).add("phone", "+15125550100", reason="asked not to call")
    with pytest.raises(ValueError, match="blocked by compliance gate"):
        await handoff_to_voice(
            env, business_id=biz["id"], phone="+15125550100", consent_ref="form"
        )


@pytest.mark.asyncio
async def test_changing_a_task_phone_drops_its_consent():
    repo = CallTasksRepo(FakeD1(_conn_with_voice()))
    task = await repo.create(
        phone="+15125550100", company_profile_id="p", consent_ref="form"
    )
    assert (await repo.update(task["id"], lead_name="A"))["consent_ref"] == "form"
    changed = await repo.update(task["id"], phone="+15125559999", consent_ref="")
    assert changed["consent_ref"] == ""


@pytest.mark.asyncio
async def test_staff_may_queue_the_leads_only_number_but_never_swap_a_blocked_one():
    from neocortex.db.repos.suppressions import SuppressionsRepo

    conn = _conn_with_voice()
    env = _FakeEnv(conn)
    db = Database(env.DB)

    mobile_only = await BusinessesRepo(db).create(name="Solo", phone="", country="US")
    await ContactsRepo(db).insert(mobile_only["id"], full_name="Bo", phone="+15125558888")
    with pytest.raises(ValueError, match="blocked by compliance gate"):
        await handoff_to_voice(env, business_id=mobile_only["id"])
    ok = await handoff_to_voice(env, business_id=mobile_only["id"], staff_call=True)
    assert ok["call_task"]["phone"] == "+15125558888"
    assert ok["call_task"]["consent_ref"] == ""

    # The business asked not to be called: do not ring its contact instead.
    opted_out = await BusinessesRepo(db).create(
        name="No thanks", phone="(512) 555-0100", country="US"
    )
    await ContactsRepo(db).insert(opted_out["id"], full_name="Al", phone="+15125557777")
    await SuppressionsRepo(db).add("phone", "+15125550100", reason="asked not to call")
    with pytest.raises(ValueError, match="blocked by compliance gate"):
        await handoff_to_voice(env, business_id=opted_out["id"], staff_call=True)
