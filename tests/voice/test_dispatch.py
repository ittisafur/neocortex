"""Tests for LiveKit JWT + `dispatch_outbound_call` (mocked Twirp fetch)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from voice_fakes import FakeRawD1Binding, new_sqlite_conn
from neocortex.db.session import Database
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.voice import dispatch as dispatch_mod
from neocortex.voice.livekit_jwt import room_admin_token, room_join_token


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _decode_jwt(token: str) -> dict[str, Any]:
    _header, payload, _sig = token.split(".")
    return json.loads(_b64url_decode(payload))


def test_room_join_token_hs256_claims():
    token = room_join_token(
        "APIkey",
        "secret-value",
        identity="browser-1",
        room="sandbox-99",
        name="Browser sandbox",
    )
    parts = token.split(".")
    assert len(parts) == 3
    payload = _decode_jwt(token)
    assert payload["iss"] == "APIkey"
    assert payload["sub"] == "browser-1"
    assert payload["name"] == "Browser sandbox"
    assert payload["video"]["roomJoin"] is True
    assert payload["video"]["room"] == "sandbox-99"
    assert payload["video"]["canPublish"] is True
    # Verify signature
    signing = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected = hmac.new(b"secret-value", signing, hashlib.sha256).digest()
    assert _b64url_decode(parts[2]) == expected


def test_room_admin_token_grants():
    payload = _decode_jwt(room_admin_token("k", "s", room="call-1"))
    assert payload["video"]["roomCreate"] is True
    assert payload["video"]["roomList"] is True
    assert payload["video"]["roomAdmin"] is True
    assert payload["video"]["room"] == "call-1"


def test_access_token_rejects_empty_join_via_helper():
    with pytest.raises(ValueError):
        room_join_token("k", "s", identity="", room="r")


def test_lk_http_base_converts_wss():
    assert dispatch_mod.lk_http_base("wss://ex.livekit.cloud") == "https://ex.livekit.cloud"
    assert dispatch_mod.lk_http_base("https://ex.livekit.cloud/") == "https://ex.livekit.cloud"


class _FetchResponse:
    def __init__(self, status: int = 200, body: dict | None = None) -> None:
        self.status = status
        self._body = json.dumps(body if body is not None else {})

    async def text(self) -> str:
        return self._body

    async def json(self) -> dict:
        return json.loads(self._body)


class _Env:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn or new_sqlite_conn(include_atlas=True))
        self.LIVEKIT_URL = "wss://test.livekit.cloud"
        self.LIVEKIT_API_KEY = "APItest"
        self.LIVEKIT_API_SECRET = "secrettest"
        self.LIVEKIT_AGENT_ID = "agent_abc"
        self.AGENT_NAME = "outbound-caller"


@pytest.mark.asyncio
async def test_dispatch_outbound_call_creates_room_and_dispatch():
    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme Plumbing")

    calls: list[tuple[str, dict]] = []

    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResponse:
        path = url.split("/twirp/")[-1]
        body = json.loads(kwargs.get("body") or "{}")
        calls.append((path, body))
        if path.endswith("CreateRoom"):
            return _FetchResponse(200, {"name": body.get("name")})
        if path.endswith("CreateDispatch"):
            return _FetchResponse(200, {"dispatch": {"id": "d1"}})
        return _FetchResponse(200, {})

    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=fake_fetch)):
        result = await dispatch_mod.dispatch_outbound_call(
            env,
            {
                "phone": "+15551234567",
                "company_profile_id": profile["id"],
                "lead_name": "Alex",
                "attempt": 2,
                "consent_ref": "test fixture",
            },
        )

    assert result["status"] == "dispatched"
    assert result["phone"] == "+15551234567"
    assert result["attempt"] == 2
    assert result["room"].startswith("call-15551234567-")
    methods = [c[0] for c in calls]
    assert "livekit.RoomService/CreateRoom" in methods
    assert "livekit.AgentDispatchService/CreateDispatch" in methods
    dispatch_body = next(b for m, b in calls if m.endswith("CreateDispatch"))
    assert dispatch_body["agent_name"] == "outbound-caller"
    meta = json.loads(dispatch_body["metadata"])
    assert meta["phone_number"] == "+15551234567"
    assert meta["company_profile_id"] == profile["id"]
    assert meta["attempt"] == 2
    from neocortex.db.repos.call_logs import CallLogsRepo

    seeded = await CallLogsRepo(Database(env.DB)).get_by_room(result["room"])
    assert seeded is not None
    assert seeded["phone_number"] == "+15551234567"
    assert seeded["outcome"] == ""
    assert seeded["reason"] == "dialing"


@pytest.mark.asyncio
async def test_dispatch_rejects_bad_phone():
    env = _Env()
    with pytest.raises(ValueError, match="country code"):
        await dispatch_mod.dispatch_outbound_call(
            env, {"phone": "5551212", "company_profile_id": "x"}
        )


@pytest.mark.asyncio
async def test_dispatch_rejects_unknown_profile():
    env = _Env()
    with pytest.raises(ValueError, match="unknown company profile"):
        await dispatch_mod.dispatch_outbound_call(
            env, {"phone": "+15551234567", "company_profile_id": "missing"}
        )


@pytest.mark.asyncio
async def test_create_room_falls_back_without_egress_on_failure():
    env = _Env()
    env.R2_ACCESS_KEY_ID = "ak"
    env.R2_SECRET_ACCESS_KEY = "sk"
    env.R2_ENDPOINT = "https://r2.example"
    env.R2_BUCKET = "tapes"
    attempts: list[dict] = []

    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResponse:
        body = json.loads(kwargs.get("body") or "{}")
        attempts.append(body)
        if "egress" in body:
            return _FetchResponse(500, {"error": "egress boom"})
        return _FetchResponse(200, {"name": body.get("name")})

    with patch.object(dispatch_mod, "fetch", AsyncMock(side_effect=fake_fetch)):
        await dispatch_mod.create_room(env, "call-1-1000")

    assert len(attempts) == 2
    assert "egress" in attempts[0]
    assert "egress" not in attempts[1]


@pytest.mark.asyncio
async def test_dispatch_blocks_unconsented_and_suppressed_numbers():
    from neocortex.db.repos.suppressions import SuppressionsRepo
    from neocortex.scout.compliance import CallBlockedError

    env = _Env()
    profile = await ProfilesRepo(Database(env.DB)).create(name="Acme")
    fetch = AsyncMock(return_value=_FetchResponse(200, {}))
    with patch.object(dispatch_mod, "fetch", fetch):
        # No business context and no consent: refused before any LiveKit call.
        with pytest.raises(CallBlockedError, match="main line"):
            await dispatch_mod.dispatch_outbound_call(
                env, {"phone": "+15551234567", "company_profile_id": profile["id"]}
            )
        # A suppression beats even documented consent.
        await SuppressionsRepo(Database(env.DB)).add("phone", "+15551234567", reason="DNC")
        with pytest.raises(CallBlockedError, match="suppression list"):
            await dispatch_mod.dispatch_outbound_call(
                env,
                {
                    "phone": "+15551234567",
                    "company_profile_id": profile["id"],
                    "consent_ref": "form",
                },
            )
    fetch.assert_not_called()
