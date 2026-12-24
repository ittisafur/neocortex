"""Dispatch tests for `neocortex.voice.internal_routes`."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle
from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.profiles import ProfilesRepo


TOKEN = "test-agent-token"


class FakeRequest:
    def __init__(
        self,
        *,
        body: Any = None,
        url: str = "https://worker.example/internal/x",
        headers: dict[str, str] | None = None,
        authed: bool = True,
    ) -> None:
        self._body = body
        self.url = url
        hdrs = dict(headers or {})
        if authed and "authorization" not in {k.lower() for k in hdrs}:
            hdrs["authorization"] = f"Bearer {TOKEN}"
        self.headers = hdrs

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


class FakeR2:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes, **_kwargs: Any) -> None:
        self.objects[key] = data


class FakeEnv:
    def __init__(
        self,
        *,
        include_atlas: bool = False,
        recordings: Any = ...,
        token: str = TOKEN,
    ) -> None:
        conn = new_sqlite_conn(include_atlas=include_atlas)
        self.DB = FakeRawD1Binding(conn)
        self._conn = conn
        self.AGENT_API_TOKEN = token
        if recordings is ...:
            self.RECORDINGS = FakeR2()
        elif recordings is not None:
            self.RECORDINGS = recordings


def _body(resp: Any) -> dict:
    return json.loads(resp.body)


@pytest.mark.asyncio
async def test_unrecognized_path_falls_through():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/api/other", "GET")
    assert resp.status == 404
    assert _body(resp) == {"error": "not found", "path": "/api/other"}


@pytest.mark.asyncio
async def test_unauthorized_without_token():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(authed=False),
        env,
        "/internal/settings",
        "GET",
    )
    assert resp.status == 401
    assert _body(resp)["detail"] == "unauthorized"


@pytest.mark.asyncio
async def test_unauthorized_wrong_token():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(headers={"authorization": "Bearer wrong"}),
        env,
        "/internal/settings",
        "GET",
    )
    assert resp.status == 401


@pytest.mark.asyncio
async def test_settings_happy_path():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/internal/settings", "GET")
    assert resp.status == 200
    body = _body(resp)
    assert body["persona_name"] == "Jake"
    assert body["market"] in ("us", "bd")
    assert "vad_silence_ms" in body


@pytest.mark.asyncio
async def test_prompt_happy_path():
    env = FakeEnv()
    resp = await handle(FakeRequest(), env, "/internal/prompt", "GET")
    assert resp.status == 200
    body = _body(resp)
    assert "{company_facts}" in body["template"]
    assert "search_company_knowledge" in body["template"]


@pytest.mark.asyncio
async def test_profile_happy_path():
    env = FakeEnv(include_atlas=True)
    created = await ProfilesRepo(Database(env.DB)).create(name="Acme Plumbing")
    resp = await handle(
        FakeRequest(url=f"https://worker.example/internal/profile?id={created['id']}"),
        env,
        "/internal/profile",
        "GET",
    )
    assert resp.status == 200
    assert _body(resp)["name"] == "Acme Plumbing"


@pytest.mark.asyncio
async def test_profile_missing_id():
    env = FakeEnv(include_atlas=True)
    resp = await handle(FakeRequest(url="/internal/profile"), env, "/internal/profile", "GET")
    assert resp.status == 400


@pytest.mark.asyncio
async def test_knowledge_search_happy_path(monkeypatch):
    import neocortex.voice.internal_routes as routes

    async def fake_search(env, profile_id, question, top_k=5):
        assert profile_id == "prof_1"
        assert question == "hours?"
        return {"snippets": "Open 9-5.", "hits": []}

    monkeypatch.setattr(routes, "search_knowledge", fake_search)
    env = FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1", "question": "hours?"}),
        env,
        "/internal/knowledge/search",
        "POST",
    )
    assert resp.status == 200
    assert _body(resp) == {"text": "Open 9-5."}


@pytest.mark.asyncio
async def test_gates_happy_path():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(
            body={"gate": "en_hello", "room": "call-15551234567-1001", "jake_voiced": True}
        ),
        env,
        "/internal/gates",
        "POST",
    )
    assert resp.status == 200
    body = _body(resp)
    assert body["ok"] is True
    passed = {g["id"]: g["passed"] for g in body["gates"]}
    assert passed["en_hello"] is True


@pytest.mark.asyncio
async def test_metrics_happy_path():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(body={"type": "turn", "reply_gap_ms": 120, "speech_ms": 40}),
        env,
        "/internal/metrics",
        "POST",
    )
    assert resp.status == 200
    assert _body(resp)["ok"] is True


@pytest.mark.asyncio
async def test_appointments_check_and_book():
    env = FakeEnv()
    check = await handle(
        FakeRequest(body={"date": "2026-10-20", "time": "10:00"}),
        env,
        "/internal/appointments/check",
        "POST",
    )
    assert check.status == 200
    assert _body(check)["available"] is True

    book = await handle(
        FakeRequest(
            body={
                "name": "Pat",
                "phone": "+15551234567",
                "date": "2026-10-20",
                "time": "10:00",
                "service": "Audit",
            }
        ),
        env,
        "/internal/appointments",
        "POST",
    )
    assert book.status == 200
    assert len(_body(book)["booking_id"]) == 8

    check2 = await handle(
        FakeRequest(body={"date": "2026-10-20", "time": "10:00"}),
        env,
        "/internal/appointments/check",
        "POST",
    )
    assert _body(check2)["available"] is False

    nxt = await handle(
        FakeRequest(body={"date": "2026-10-20", "time": "10:00", "market": "us"}),
        env,
        "/internal/appointments/next",
        "POST",
    )
    assert nxt.status == 200
    assert "at" in _body(nxt)["next"]

    late = await handle(
        FakeRequest(
            body={
                "date": "2026-10-20",
                "time": "22:00",
                "market": "us",
                "timezone": "America/Chicago",
            }
        ),
        env,
        "/internal/appointments/next",
        "POST",
    )
    assert late.status == 200
    nxt_late = _body(late)["next"]
    assert nxt_late.startswith("2026-10-21")
    assert "09:00" in nxt_late


@pytest.mark.asyncio
async def test_calls_updates_task_on_final_outcome():
    env = FakeEnv()
    task = await CallTasksRepo(Database(env.DB)).create(
        phone="+15551234567",
        company_profile_id="prof_1",
        lead_name="Pat",
    )
    assert task["status"] == "queued"

    resp = await handle(
        FakeRequest(
            body={
                "phone_number": "+15551234567",
                "lead_name": "Pat",
                "outcome": "booked",
                "reason": "demo",
                "duration_seconds": 42,
                "room": "call-15551234567-1001",
            }
        ),
        env,
        "/internal/calls",
        "POST",
    )
    assert resp.status == 200
    assert _body(resp)["ok"] is True

    refreshed = await CallTasksRepo(Database(env.DB)).get(task["id"])
    assert refreshed is not None
    assert refreshed["status"] == "done"
    assert refreshed["outcome"] == "booked"


@pytest.mark.asyncio
async def test_calls_matches_task_by_call_task_id():
    env = FakeEnv()
    repo = CallTasksRepo(Database(env.DB))
    target = await repo.create(phone="+15551234567", company_profile_id="prof_1")
    newer = await repo.create(phone="+15551234567", company_profile_id="prof_1")

    resp = await handle(
        FakeRequest(
            body={
                "phone_number": "+15551234567",
                "outcome": "no_answer",
                "room": "call-15551234567-1002",
                "call_task_id": target["id"],
            }
        ),
        env,
        "/internal/calls",
        "POST",
    )
    assert resp.status == 200

    refreshed = await repo.get(target["id"])
    assert refreshed["status"] == "done"
    assert refreshed["outcome"] == "no_answer"
    untouched = await repo.get(newer["id"])
    assert untouched["status"] == "queued"


@pytest.mark.asyncio
async def test_calls_unknown_call_task_id_falls_back_to_phone():
    env = FakeEnv()
    repo = CallTasksRepo(Database(env.DB))
    task = await repo.create(phone="+15551234567", company_profile_id="prof_1")

    resp = await handle(
        FakeRequest(
            body={
                "phone_number": "+15551234567",
                "outcome": "booked",
                "room": "call-15551234567-1003",
                "call_task_id": "missing-task",
            }
        ),
        env,
        "/internal/calls",
        "POST",
    )
    assert resp.status == 200
    refreshed = await repo.get(task["id"])
    assert refreshed["status"] == "done"


@pytest.mark.asyncio
async def test_errors_happy_path():
    env = FakeEnv()
    resp = await handle(
        FakeRequest(body={"source": "agent", "message": "boom", "detail": "stack"}),
        env,
        "/internal/errors",
        "POST",
    )
    assert resp.status == 200
    assert _body(resp)["ok"] is True


@pytest.mark.asyncio
async def test_recordings_without_binding_returns_503():
    env = FakeEnv(recordings=None)
    resp = await handle(
        FakeRequest(
            body={
                "room": "call-15551234567-1001",
                "kind": "mix",
                "data_base64": base64.b64encode(b"RIFF....").decode(),
            }
        ),
        env,
        "/internal/recordings",
        "POST",
    )
    assert resp.status == 503
    assert "R2" in _body(resp)["detail"]


@pytest.mark.asyncio
async def test_recordings_missing_binding_beats_bad_body():
    env = FakeEnv(recordings=None)
    resp = await handle(
        FakeRequest(body={"room": "bad", "kind": "mix"}),
        env,
        "/internal/recordings",
        "POST",
    )
    assert resp.status == 503
    assert "R2" in _body(resp)["detail"]


@pytest.mark.asyncio
async def test_recordings_happy_path():
    env = FakeEnv()
    payload = base64.b64encode(b"RIFFWAVDATA").decode()
    resp = await handle(
        FakeRequest(
            body={
                "room": "call-15551234567-1001",
                "phone": "+15551234567",
                "kind": "jake",
                "data_base64": payload,
            }
        ),
        env,
        "/internal/recordings",
        "POST",
    )
    assert resp.status == 200
    body = _body(resp)
    assert body["ok"] is True
    assert body["key"] == "calls/call-15551234567-1001/jake.wav"
    assert body["bytes"] == len(b"RIFFWAVDATA")
    assert env.RECORDINGS.objects[body["key"]] == b"RIFFWAVDATA"


@pytest.mark.asyncio
async def test_redial_uses_dispatch_module():
    """Dispatch module is present — redial validates profile / LiveKit path."""
    from unittest.mock import AsyncMock, patch

    env = FakeEnv(include_atlas=True)
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")

    with patch(
        "neocortex.voice.dispatch.dispatch_outbound_call",
        AsyncMock(
            return_value={
                "status": "dispatched",
                "room": "call-15551234567-1111",
                "phone": "+15551234567",
                "attempt": 2,
            }
        ),
    ) as mocked:
        resp = await handle(
            FakeRequest(
                body={
                    "phone": "+15551234567",
                    "company_profile_id": profile["id"],
                    "attempt": 2,
                }
            ),
            env,
            "/internal/redial",
            "POST",
        )
    assert resp.status == 200
    assert _body(resp)["status"] == "dispatched"
    mocked.assert_awaited_once()


@pytest.mark.asyncio
async def test_redial_requires_company_profile_id():
    env = FakeEnv(include_atlas=True)
    resp = await handle(
        FakeRequest(body={"phone": "+15551234567"}),
        env,
        "/internal/redial",
        "POST",
    )
    assert resp.status == 400
    assert "company_profile_id" in _body(resp)["detail"]


@pytest.mark.asyncio
async def test_calls_removal_request_suppresses_number():
    from neocortex.db.repos.suppressions import SuppressionsRepo

    env = FakeEnv()

    async def post(outcome: str, reason: str, room: str):
        return await handle(
            FakeRequest(
                body={
                    "phone_number": "+15551234567",
                    "outcome": outcome,
                    "reason": reason,
                    "room": room,
                }
            ),
            env,
            "/internal/calls",
            "POST",
        )

    # Plain "not interested" is not a do-not-call request.
    assert (await post("not_interested", "price too high", "call-1-1")).status == 200
    repo = SuppressionsRepo(Database(env.DB))
    assert not await repo.is_suppressed("phone", "+15551234567")

    assert (await post("not_interested", "requested removal", "call-1-2")).status == 200
    assert await repo.is_suppressed("phone", "+15551234567")
