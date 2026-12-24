"""Signed-in staff may call any number; the do-not-call list still wins."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from test_dial_safety import _bearer, _Env, _FakeRequest, _livekit_fetch, _queued_task, handle
from neocortex.auth.sessions import new_expiry
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.db.session import Database
from neocortex.voice import dispatch as dispatch_mod

# `seller` is an older role that live accounts still have.
STAFF = ("operator", "admin", "superadmin", "seller")
# A Bangladesh mobile: market "OTHER", no business behind it.
PHONE = "+8801712345678"


async def _cookie(env: _Env, role: str) -> dict[str, str]:
    db = Database(env.DB)
    await UsersRepo(db).create(
        id=f"user_{role}", email=f"{role}@example.com", name=role,
        password_hash="unused", role=role,
    )
    await SessionsRepo(db).create(
        user_id=f"user_{role}", token=f"sess-{role}", expires_at=new_expiry()
    )
    return {"cookie": f"session=sess-{role}"}


async def _post(env: _Env, path: str, headers: dict, body: Any = None, calls=None):
    calls = calls if calls is not None else []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        return await handle(_FakeRequest(body=body, headers=headers), env, path, "POST")


async def _dial(env: _Env, headers: dict, calls=None, **extra: Any):
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    body = {"phone": PHONE, "company_profile_id": profile["id"], **extra}
    return await _post(env, "/api/call", headers, body, calls), body


@pytest.mark.asyncio
@pytest.mark.parametrize("role", STAFF)
async def test_staff_can_call_any_number_and_it_is_logged(role: str):
    env = _Env()
    calls: list[str] = []
    res, _ = await _dial(env, await _cookie(env, role), calls)
    assert res.status == 200, res.body
    assert sum(path.endswith("CreateDispatch") for path in calls) == 1
    logs = await ErrorLogsRepo(Database(env.DB)).list()
    assert any(f"by=user_{role}" in str(row["detail"]) for row in logs)


@pytest.mark.asyncio
async def test_demo_and_automated_callers_stay_blocked():
    env = _Env()
    calls: list[str] = []
    demo, _ = await _dial(env, await _cookie(env, "demo"), calls)
    assert demo.status == 403
    # A caller cannot claim to be staff through the body.
    machine, _ = await _dial(env, _bearer(env), calls, staff_call=True, placed_by="user_admin")
    assert machine.status == 403
    assert "Call blocked" in json.loads(machine.body)["detail"]
    assert not any(path.endswith("CreateDispatch") for path in calls)


@pytest.mark.asyncio
async def test_staff_cannot_call_someone_who_asked_not_to_be_called():
    env = _Env()
    await SuppressionsRepo(Database(env.DB)).add("phone", PHONE, reason="asked")
    calls: list[str] = []
    res, _ = await _dial(env, await _cookie(env, "superadmin"), calls)
    assert res.status == 403
    assert "suppression list" in json.loads(res.body)["detail"]
    assert not any(p.endswith("CreateDispatch") for p in calls)


@pytest.mark.asyncio
async def test_staff_can_dial_a_queued_call_that_was_blocked_before():
    env = _Env()
    _profile, task = await _queued_task(env, consent_ref="")
    path = f"/api/call-tasks/{task['id']}/dial"
    assert (await _post(env, path, _bearer(env))).status == 403
    assert (await _post(env, path, await _cookie(env, "operator"))).status == 200


@pytest.mark.asyncio
async def test_jake_may_retry_a_placed_call_but_not_start_one():
    env = _Env()
    headers = await _cookie(env, "admin")
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    retry = {"phone": PHONE, "company_profile_id": profile["id"], "attempt": 2}
    assert (await _post(env, "/internal/redial", _bearer(env), retry)).status == 403

    placed, _ = await _dial(env, headers)
    assert placed.status == 200
    assert (await _post(env, "/internal/redial", _bearer(env), retry)).status == 200
    other = {**retry, "phone": "+8801712345679"}
    assert (await _post(env, "/internal/redial", _bearer(env), other)).status == 403

    await SuppressionsRepo(Database(env.DB)).add("phone", PHONE, reason="asked")
    again = await _post(env, "/internal/redial", _bearer(env), {**retry, "attempt": 3})
    assert again.status == 403
