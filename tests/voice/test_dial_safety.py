"""Dial, redial, and related safety rules against a fake LiveKit."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.exc import OperationalError

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle
from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.voice import dispatch as dispatch_mod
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


class _FetchResponse:
    def __init__(self, status: int, payload: dict) -> None:
        self.status = status
        self._payload = payload

    async def text(self) -> str:
        return json.dumps(self._payload)

    async def json(self) -> dict:
        return self._payload


def _bearer(env: _Env) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


def _livekit_fetch(calls: list[str], *, hold: asyncio.Event | None = None):
    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResponse:
        path = url.split("/twirp/")[-1]
        calls.append(path)
        if hold is not None:
            await hold.wait()
        body = json.loads(kwargs.get("body") or "{}")
        if path.endswith("CreateRoom"):
            return _FetchResponse(200, {"name": body.get("name")})
        if path.endswith("CreateDispatch"):
            return _FetchResponse(200, {"dispatch": {"id": "d1"}})
        if path.endswith("ListRooms"):
            return _FetchResponse(200, {"rooms": []})
        return _FetchResponse(200, {})

    return fake_fetch


async def _queued_task(env: _Env, **kwargs: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    fields = {
        "phone": "+15125550100",
        "company_profile_id": profile["id"],
        "consent_ref": "test fixture",
        **kwargs,
    }
    task = await CallTasksRepo(Database(env.DB)).create(**fields)
    return profile, task


@pytest.mark.asyncio
async def test_dial_endpoint_places_one_call_through_livekit():
    env = _Env()
    _profile, task = await _queued_task(env)
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 200
    body = json.loads(res.body)
    assert body["task"]["status"] == "dialing"
    assert body["dispatch"]["status"] == "dispatched"
    assert any(path.endswith("CreateRoom") for path in calls)
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["status"] == "dialing"
    assert stored["room"] == body["dispatch"]["room"]


@pytest.mark.asyncio
async def test_concurrent_dials_dispatch_once():
    env = _Env()
    _profile, task = await _queued_task(env)
    calls: list[str] = []
    hold = asyncio.Event()
    with patch.object(
        dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls, hold=hold))
    ):
        first = asyncio.create_task(
            handle(
                _FakeRequest(headers=_bearer(env)),
                env,
                f"/api/call-tasks/{task['id']}/dial",
                "POST",
            )
        )
        second = asyncio.create_task(
            handle(
                _FakeRequest(headers=_bearer(env)),
                env,
                f"/api/call-tasks/{task['id']}/dial",
                "POST",
            )
        )
        await asyncio.sleep(0.05)
        hold.set()
        results = await asyncio.gather(first, second)
    statuses = sorted(res.status for res in results)
    assert statuses == [200, 400]
    assert sum(1 for path in calls if path.endswith("CreateDispatch")) == 1
    loser = next(res for res in results if res.status == 400)
    assert json.loads(loser.body)["detail"] == "task is not available to dial"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["dialing", "done", "cancelled"])
async def test_dial_rejects_unavailable_status_without_dispatch(status: str):
    env = _Env()
    _profile, task = await _queued_task(env)
    await CallTasksRepo(Database(env.DB)).update(task["id"], status=status)
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 400
    assert json.loads(res.body)["detail"] == "task is not available to dial"
    assert calls == []


@pytest.mark.asyncio
async def test_dial_without_consent_is_blocked_and_marks_failed():
    env = _Env()
    _profile, task = await _queued_task(env, consent_ref="")
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 403
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["status"] == "failed"
    assert calls == []


@pytest.mark.asyncio
async def test_dial_suppressed_number_is_blocked_and_marks_failed():
    env = _Env()
    _profile, task = await _queued_task(env)
    await SuppressionsRepo(Database(env.DB)).add("phone", task["phone"], reason="DNC")
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 403
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["status"] == "failed"
    assert calls == []


@pytest.mark.asyncio
async def test_dial_is_not_gated_on_booking_hours():
    """Outbound dial has no calling-hours check; booking hours stay on /next."""
    env = _Env()
    _profile, task = await _queued_task(env)
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 200
    assert any(path.endswith("CreateDispatch") for path in calls)


@pytest.mark.asyncio
async def test_api_call_bangla_gate_blocks_before_dispatch():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(
                body={
                    "phone": "+15125550100",
                    "company_profile_id": profile["id"],
                    "language": "bn",
                    "consent_ref": "test fixture",
                },
                headers=_bearer(env),
            ),
            env,
            "/api/call",
            "POST",
        )
    assert res.status == 403
    assert "Bangla is locked" in json.loads(res.body)["detail"]
    assert not any(path.endswith("CreateDispatch") for path in calls)


@pytest.mark.asyncio
async def test_redial_cap_is_three():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(
                body={
                    "phone": "+15125550100",
                    "company_profile_id": profile["id"],
                    "attempt": 4,
                    "consent_ref": "test fixture",
                },
                headers=_bearer(env),
            ),
            env,
            "/internal/redial",
            "POST",
        )
    assert res.status == 409
    assert json.loads(res.body)["detail"] == "Max redial attempts reached"
    assert calls == []


@pytest.mark.asyncio
async def test_failed_room_write_does_not_make_the_task_dialable_again():
    env = _Env()
    _profile, task = await _queued_task(env)
    calls: list[str] = []
    real_update = CallTasksRepo.update

    async def fail_room_write(self, task_id, **kwargs):
        if kwargs.get("room"):
            raise RuntimeError("room write failed")
        return await real_update(self, task_id, **kwargs)

    with (
        patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))),
        patch.object(CallTasksRepo, "update", fail_room_write),
    ):
        first = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
        second = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert first.status == 200
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["status"] == "dialing"
    assert second.status == 400
    assert sum(1 for path in calls if path.endswith("CreateDispatch")) == 1


@pytest.mark.asyncio
async def test_patch_after_claim_cannot_rewrite_phone_or_consent():
    env = _Env()
    _profile, task = await _queued_task(env, consent_ref="")
    await CallTasksRepo(Database(env.DB)).claim_for_dial(task["id"])
    res = await handle(
        _FakeRequest(
            body={
                "phone": "+15125550199",
                "consent_ref": "new",
                "company_profile_id": task["company_profile_id"],
            },
            headers=_bearer(env),
        ),
        env,
        f"/api/call-tasks/{task['id']}",
        "PATCH",
    )
    assert res.status == 400
    assert json.loads(res.body)["detail"] == "only queued or failed tasks can be edited"
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["phone"] == "+15125550100"
    assert stored["consent_ref"] == ""
    assert stored["status"] == "dialing"


@pytest.mark.asyncio
async def test_cancel_after_claim_does_not_mark_cancelled():
    env = _Env()
    _profile, task = await _queued_task(env)
    await CallTasksRepo(Database(env.DB)).claim_for_dial(task["id"])
    res = await handle(
        _FakeRequest(headers=_bearer(env)),
        env,
        f"/api/call-tasks/{task['id']}/cancel",
        "POST",
    )
    assert res.status == 400
    assert json.loads(res.body)["detail"] == "only queued or failed tasks can be cancelled"
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["status"] == "dialing"


@pytest.mark.asyncio
async def test_patch_to_a_new_phone_drops_old_consent():
    env = _Env()
    _profile, task = await _queued_task(env)
    res = await handle(
        _FakeRequest(
            body={"phone": "+15125550199"},
            headers=_bearer(env),
        ),
        env,
        f"/api/call-tasks/{task['id']}",
        "PATCH",
    )
    assert res.status == 200
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert stored["phone"] == "+15125550199"
    assert stored["consent_ref"] == ""


@pytest.mark.asyncio
async def test_gate_uses_claimed_empty_consent_not_a_later_row():
    env = _Env()
    _profile, task = await _queued_task(env, consent_ref="")
    await CallTasksRepo(Database(env.DB)).update(
        task["id"], phone="+15125550199", consent_ref="new"
    )
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        with pytest.raises(Exception):
            await dispatch_mod.dispatch_outbound_call(
                env,
                {
                    "phone": "+15125550100",
                    "company_profile_id": task["company_profile_id"],
                    "call_task_id": task["id"],
                    "consent_ref": "",
                    "business_id": "",
                },
            )
    assert calls == []


@pytest.mark.asyncio
async def test_dial_sql_error_does_not_leak_sql_or_become_400():
    env = _Env()
    _profile, task = await _queued_task(env)
    err = OperationalError(
        "UPDATE call_tasks SET company_profile_id=?",
        {},
        Exception("disk I/O"),
    )
    with patch.object(
        routes_mod, "dispatch_outbound_call", AsyncMock(side_effect=err)
    ):
        res = await handle(
            _FakeRequest(headers=_bearer(env)),
            env,
            f"/api/call-tasks/{task['id']}/dial",
            "POST",
        )
    assert res.status == 500
    detail = json.loads(res.body)["detail"]
    assert "disk I/O" in detail
    assert "[SQL:" not in detail
    assert "company_profile_id" not in detail
    stored = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert stored is not None
    assert "[SQL:" not in stored["error"]
    assert stored["status"] == "failed"


@pytest.mark.asyncio
async def test_redial_sql_error_stays_500():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    err = OperationalError(
        "SELECT company_profile_id FROM call_tasks",
        {},
        Exception("disk I/O"),
    )
    with patch.object(
        dispatch_mod, "dispatch_outbound_call", AsyncMock(side_effect=err)
    ):
        res = await handle(
            _FakeRequest(
                body={
                    "phone": "+15125550100",
                    "company_profile_id": profile["id"],
                    "consent_ref": "test fixture",
                },
                headers=_bearer(env),
            ),
            env,
            "/internal/redial",
            "POST",
        )
    assert res.status == 500
    detail = json.loads(res.body)["detail"]
    assert detail.startswith("Redial failed:")
    assert "[SQL:" not in detail
    assert "company_profile_id" not in detail


@pytest.mark.asyncio
async def test_recording_key_rejects_dotdot_and_streams_body():
    env = _Env()

    class _Stream:
        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = list(chunks)

        def __aiter__(self):
            return self

        async def __anext__(self) -> bytes:
            if not self._chunks:
                raise StopAsyncIteration
            return self._chunks.pop(0)

    class _Obj:
        def __init__(self) -> None:
            self.body = _Stream([b"RIFF", b"WAVE"])
            self.httpMetadata = type("M", (), {"contentType": "audio/wav"})()

        async def text(self) -> str:
            raise AssertionError("recording stream must not be decoded as text")

    class _Bucket:
        async def get(self, key: str):
            assert key == "calls/call-1/mix.wav"
            return _Obj()

    env.RECORDINGS = _Bucket()
    bad = await handle(
        _FakeRequest(
            url="http://x/api/recordings/file?key=calls/../secret.wav",
            headers=_bearer(env),
        ),
        env,
        "/api/recordings/file",
        "GET",
    )
    assert bad.status == 400
    assert json.loads(bad.body)["detail"] == "invalid key"

    ok = await handle(
        _FakeRequest(
            url="http://x/api/recordings/file?key=calls/call-1/mix.wav",
            headers=_bearer(env),
        ),
        env,
        "/api/recordings/file",
        "GET",
    )
    assert ok.status == 200
    assert ok.raw_body == b"RIFFWAVE"


@pytest.mark.asyncio
async def test_sandbox_token_expires_in_one_hour():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    calls: list[str] = []
    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=_livekit_fetch(calls))):
        res = await handle(
            _FakeRequest(
                body={"company_profile_id": profile["id"]},
                headers=_bearer(env),
            ),
            env,
            "/api/sandbox/token",
            "POST",
        )
    assert res.status == 200
    token = json.loads(res.body)["token"]
    payload = token.split(".")[1]
    padded = payload + "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    assert claims["exp"] - claims["nbf"] == 3600
