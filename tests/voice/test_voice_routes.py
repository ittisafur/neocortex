"""Tests for `neocortex.voice.routes` operator APIs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle
from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.voice import routes as routes_mod


class _FakeRequest:
    def __init__(
        self,
        url: str = "",
        body: Any = None,
        headers: dict | None = None,
    ) -> None:
        self.url = url
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class _Env:
    def __init__(self) -> None:
        self.DB = FakeRawD1Binding(new_sqlite_conn(include_atlas=True))
        self.LIVEKIT_URL = "wss://test.livekit.cloud"
        self.LIVEKIT_API_KEY = "APItest"
        self.LIVEKIT_API_SECRET = "secrettest"
        self.LIVEKIT_AGENT_ID = "agent_abc"
        self.AGENT_API_TOKEN = "agent-secret"
        self.SCOUT_API_TOKEN = "scout-secret"
        self.AGENT_NAME = "outbound-caller"


def _bearer(env: _Env, which: str = "agent") -> dict[str, str]:
    token = env.AGENT_API_TOKEN if which == "agent" else env.SCOUT_API_TOKEN
    return {"authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = _Env()
    res = await handle(_FakeRequest(), env, "/api/not-a-voice-route", "GET")
    assert res.status == 404
    assert json.loads(res.body) == {
        "error": "not found",
        "path": "/api/not-a-voice-route",
    }


@pytest.mark.asyncio
async def test_calls_list_requires_auth():
    env = _Env()
    res = await handle(_FakeRequest(url="http://x/api/calls"), env, "/api/calls", "GET")
    assert res.status == 401


@pytest.mark.asyncio
async def test_list_calls_empty_with_bearer():
    env = _Env()
    res = await handle(
        _FakeRequest(url="http://x/api/calls", headers=_bearer(env)),
        env,
        "/api/calls",
        "GET",
    )
    assert res.status == 200
    assert json.loads(res.body) == []


@pytest.mark.asyncio
async def test_get_call_by_id():
    env = _Env()
    call = await CallLogsRepo(Database(env.DB)).create(
        phone_number="+1555", outcome="booked", room="call-1555-1111"
    )
    res = await handle(
        _FakeRequest(headers=_bearer(env)),
        env,
        f"/api/calls/{call['id']}",
        "GET",
    )
    assert res.status == 200
    assert json.loads(res.body)["outcome"] == "booked"


@pytest.mark.asyncio
async def test_settings_get_and_post():
    env = _Env()
    get_res = await handle(
        _FakeRequest(headers=_bearer(env)), env, "/api/settings", "GET"
    )
    assert get_res.status == 200
    body = json.loads(get_res.body)
    assert "settings" in body
    assert body["settings"]["persona_name"] == "Jake"

    post_res = await handle(
        _FakeRequest(
            body={"persona_name": "Ada", "voice": "cedar"},
            headers=_bearer(env),
        ),
        env,
        "/api/settings",
        "POST",
    )
    assert post_res.status == 200
    assert json.loads(post_res.body)["settings"]["persona_name"] == "Ada"


@pytest.mark.asyncio
async def test_call_tasks_post_requires_scout_or_agent_token():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    # Session-only would fail — no cookie, wrong token
    res = await handle(
        _FakeRequest(
            body={
                "phone": "+15551234567",
                "company_profile_id": profile["id"],
                "auto_dial": False,
            },
            headers={"authorization": "Bearer wrong"},
        ),
        env,
        "/api/call-tasks",
        "POST",
    )
    assert res.status == 401


@pytest.mark.asyncio
async def test_call_tasks_post_creates_without_dial():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    res = await handle(
        _FakeRequest(
            body={
                "phone": "+15551234567",
                "company_profile_id": profile["id"],
                "lead_name": "Sam",
                "scout_handoff_id": "ho-1",
                "consent_ref": "test fixture",
                "auto_dial": False,
            },
            headers=_bearer(env, "scout"),
        ),
        env,
        "/api/call-tasks",
        "POST",
    )
    assert res.status == 201
    body = json.loads(res.body)
    assert body["task"]["status"] == "queued"
    assert body["task"]["phone"] == "+15551234567"
    assert body["task"]["scout_handoff_id"] == "ho-1"


@pytest.mark.asyncio
async def test_call_tasks_post_auto_dial():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")

    async def fake_dispatch(e, body, **_kwargs):
        return {
            "status": "dispatched",
            "room": "call-15551234567-4242",
            "phone": body["phone"],
            "attempt": 1,
        }

    with patch.object(
        routes_mod, "dispatch_outbound_call", AsyncMock(side_effect=fake_dispatch)
    ):
        res = await handle(
            _FakeRequest(
                body={
                    "phone": "+15551234567",
                    "company_profile_id": profile["id"],
                    "consent_ref": "test fixture",
                    "auto_dial": True,
                },
                headers=_bearer(env, "scout"),
            ),
            env,
            "/api/call-tasks",
            "POST",
        )
    assert res.status == 201
    body = json.loads(res.body)
    assert body["task"]["status"] == "dialing"
    assert body["dispatch"]["room"] == "call-15551234567-4242"


@pytest.mark.asyncio
async def test_post_call_dispatches():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")

    async def fake_ready(e):
        return {"registered": True, "status": "ok"}

    async def fake_dispatch(e, body, **_kwargs):
        return {
            "status": "dispatched",
            "room": "call-15551234567-9999",
            "phone": body["phone"],
            "attempt": 1,
        }

    with (
        patch.object(routes_mod, "livekit_agent_ready", AsyncMock(side_effect=fake_ready)),
        patch.object(
            routes_mod, "dispatch_outbound_call", AsyncMock(side_effect=fake_dispatch)
        ),
        patch.object(
            routes_mod,
            "resolve_dispatch_profile",
            AsyncMock(
                return_value={"profile": profile, "requested_service": "Plumbing"}
            ),
        ),
    ):
        res = await handle(
            _FakeRequest(
                body={"phone": "+15551234567", "company_profile_id": profile["id"]},
                headers=_bearer(env),
            ),
            env,
            "/api/call",
            "POST",
        )
    assert res.status == 200
    assert json.loads(res.body)["status"] == "dispatched"


@pytest.mark.asyncio
async def test_call_drop():
    env = _Env()

    async def fake_drop(e, room=None):
        return {"dropped": [room or "call-1-1"]}

    with patch.object(routes_mod, "drop_live_rooms", AsyncMock(side_effect=fake_drop)):
        res = await handle(
            _FakeRequest(
                body={"room": "call-1555-1000"},
                headers=_bearer(env),
            ),
            env,
            "/api/call/drop",
            "POST",
        )
    assert res.status == 200
    assert json.loads(res.body)["ok"] is True


@pytest.mark.asyncio
async def test_calls_live_lists_rooms():
    env = _Env()
    await CallLogsRepo(Database(env.DB)).create(
        phone_number="+15551234567",
        lead_name="Alex",
        outcome="",
        reason="dialing",
        room="call-15551234567-4242",
    )

    async def fake_live(e):
        return [
            {
                "room": "call-15551234567-4242",
                "phone": "+15551234567",
                "lead_name": "",
                "participants": 2,
                "attempt": 1,
                "operator_drop": False,
            }
        ]

    with patch.object(routes_mod, "list_live_call_rooms", AsyncMock(side_effect=fake_live)):
        res = await handle(
            _FakeRequest(url="http://x/api/calls/live", headers=_bearer(env)),
            env,
            "/api/calls/live",
            "GET",
        )
    assert res.status == 200
    body = json.loads(res.body)
    assert body["active_calls"] == 1
    assert body["rooms"][0]["lead_name"] == "Alex"
    assert body["rooms"][0]["call_log_id"]


@pytest.mark.asyncio
async def test_call_status():
    env = _Env()

    async def fake_inspect(e, room):
        return {
            "exists": True,
            "participants": 2,
            "publishers": 2,
            "identities": ["sip_x", "agent"],
            "phase": "connected",
            "room": room,
            "operator_drop": False,
        }

    with patch.object(routes_mod, "inspect_room", AsyncMock(side_effect=fake_inspect)):
        res = await handle(
            _FakeRequest(
                url="http://x/api/call-status?room=call-1-1",
                headers=_bearer(env),
            ),
            env,
            "/api/call-status",
            "GET",
        )
    assert res.status == 200
    assert json.loads(res.body)["phase"] == "connected"


@pytest.mark.asyncio
async def test_call_progress():
    env = _Env()
    await CallLogsRepo(Database(env.DB)).create(
        phone_number="+15551234567", outcome="no_answer", reason="408 timeout"
    )
    with patch.object(
        routes_mod,
        "inspect_room",
        AsyncMock(
            return_value={
                "exists": False,
                "participants": 0,
                "publishers": 0,
                "identities": [],
                "phase": "gone",
                "room": "",
                "operator_drop": False,
            }
        ),
    ):
        res = await handle(
            _FakeRequest(
                url="http://x/api/call-progress?phone=%2B15551234567",
                headers=_bearer(env),
            ),
            env,
            "/api/call-progress",
            "GET",
        )
    assert res.status == 200
    body = json.loads(res.body)
    assert body["phone"] == "+15551234567"
    assert body["latest_call"]["outcome"] == "no_answer"


@pytest.mark.asyncio
async def test_sandbox_token():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")

    with (
        patch.object(
            routes_mod,
            "livekit_agent_ready",
            AsyncMock(return_value={"registered": True, "status": "ok"}),
        ),
        patch.object(
            routes_mod,
            "resolve_dispatch_profile",
            AsyncMock(
                return_value={"profile": profile, "requested_service": "Plumbing"}
            ),
        ),
        patch.object(routes_mod, "create_room", AsyncMock(return_value={})),
        patch.object(routes_mod, "create_agent_dispatch", AsyncMock(return_value={})),
    ):
        res = await handle(
            _FakeRequest(
                body={"company_profile_id": profile["id"], "lead_name": "Pat"},
                headers=_bearer(env),
            ),
            env,
            "/api/sandbox/token",
            "POST",
        )
    assert res.status == 200
    body = json.loads(res.body)
    assert "token" in body
    assert body["room"].startswith("sandbox-")
    assert body["identity"].startswith("browser-")


@pytest.mark.asyncio
async def test_metrics_latency_and_shift_stub():
    env = _Env()
    lat = await handle(
        _FakeRequest(headers=_bearer(env)), env, "/api/metrics/latency", "GET"
    )
    assert lat.status == 200
    shift = await handle(
        _FakeRequest(url="http://x/api/shift?range=today", headers=_bearer(env)),
        env,
        "/api/shift",
        "GET",
    )
    assert shift.status == 200
    assert "kpis" in json.loads(shift.body)


@pytest.mark.asyncio
async def test_list_call_tasks():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    await CallTasksRepo(Database(env.DB)).create(
        phone="+1555", company_profile_id=profile["id"]
    )
    res = await handle(
        _FakeRequest(url="http://x/api/call-tasks?limit=10", headers=_bearer(env)),
        env,
        "/api/call-tasks",
        "GET",
    )
    assert res.status == 200
    assert len(json.loads(res.body)["tasks"]) == 1


@pytest.mark.asyncio
async def test_patch_call_task_queued():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    task = await CallTasksRepo(Database(env.DB)).create(
        phone="+15551234567",
        company_profile_id=profile["id"],
        lead_name="Before",
    )
    res = await handle(
        _FakeRequest(
            body={"lead_name": "After", "messaging_angle": "ROI"},
            headers=_bearer(env),
        ),
        env,
        f"/api/call-tasks/{task['id']}",
        "PATCH",
    )
    assert res.status == 200
    body = json.loads(res.body)
    assert body["task"]["lead_name"] == "After"
    assert body["task"]["messaging_angle"] == "ROI"
    assert body["task"]["phone"] == "+15551234567"


@pytest.mark.asyncio
async def test_patch_call_task_leaves_unrelated_row():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    target = await CallTasksRepo(Database(env.DB)).create(
        phone="+15551234567",
        company_profile_id=profile["id"],
        lead_name="Before",
    )
    other = await CallTasksRepo(Database(env.DB)).create(
        phone="+15557654321",
        company_profile_id=profile["id"],
        lead_name="Keep",
    )
    res = await handle(
        _FakeRequest(
            body={"lead_name": "After"},
            headers=_bearer(env),
        ),
        env,
        f"/api/call-tasks/{target['id']}",
        "PATCH",
    )
    assert res.status == 200
    untouched = await CallTasksRepo(Database(env.DB)).get(other["id"])
    assert untouched is not None
    assert untouched["lead_name"] == "Keep"
    assert untouched["phone"] == "+15557654321"


@pytest.mark.asyncio
async def test_cancel_call_task():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    task = await CallTasksRepo(Database(env.DB)).create(
        phone="+1555", company_profile_id=profile["id"]
    )
    res = await handle(
        _FakeRequest(headers=_bearer(env)),
        env,
        f"/api/call-tasks/{task['id']}/cancel",
        "POST",
    )
    assert res.status == 200
    assert json.loads(res.body)["task"]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_patch_call_task_rejects_dialing():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    task = await CallTasksRepo(Database(env.DB)).create(
        phone="+1555", company_profile_id=profile["id"]
    )
    await CallTasksRepo(Database(env.DB)).update(task["id"], status="dialing")
    res = await handle(
        _FakeRequest(body={"lead_name": "Nope"}, headers=_bearer(env)),
        env,
        f"/api/call-tasks/{task['id']}",
        "PATCH",
    )
    assert res.status == 400


@pytest.mark.asyncio
async def test_appointments_errors_texts_recordings():
    env = _Env()
    headers = _bearer(env)
    for path in (
        "/api/appointments",
        "/api/errors",
        "/api/texts",
        "/api/recordings",
    ):
        res = await handle(
            _FakeRequest(url=f"http://x{path}", headers=headers), env, path, "GET"
        )
        assert res.status == 200, path


@pytest.mark.asyncio
async def test_call_tasks_post_blocked_without_consent_creates_nothing():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    res = await handle(
        _FakeRequest(
            body={
                "phone": "+15551234567",
                "company_profile_id": profile["id"],
                "auto_dial": False,
            },
            headers=_bearer(env, "scout"),
        ),
        env,
        "/api/call-tasks",
        "POST",
    )
    assert res.status == 403
    assert "main line" in json.loads(res.body)["detail"]
    assert [dict(r) for r in env.DB._conn.execute("SELECT id FROM call_tasks").fetchall()] == []
