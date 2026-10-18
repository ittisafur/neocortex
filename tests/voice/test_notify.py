"""Tests for `neocortex.voice.notify.send_desk_email`."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest

if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        _fw = types.ModuleType("workers")

        class _FakeResponse:
            def __init__(
                self, body: str = "", status: int = 200, headers: dict | None = None
            ) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        async def _noop_fetch(url: str, **kwargs: Any) -> Any:
            raise RuntimeError("fetch not mocked")

        _fw.Response = _FakeResponse
        _fw.fetch = _noop_fetch
        sys.modules["workers"] = _fw

if not hasattr(sys.modules["workers"], "fetch"):

    async def _noop_fetch2(url: str, **kwargs: Any) -> Any:
        raise RuntimeError("fetch not mocked")

    sys.modules["workers"].fetch = _noop_fetch2

from neocortex.voice import notify as notify_mod
from neocortex.voice.notify import SUPERADMIN_EMAIL, is_superadmin, send_desk_email


class _FetchResp:
    def __init__(self, status: int, data: dict) -> None:
        self.status = status
        self._data = data

    async def json(self) -> dict:
        return self._data


class _Env:
    def __init__(self, **kwargs: Any) -> None:
        for k, v in kwargs.items():
            setattr(self, k, v)


def test_is_superadmin():
    assert is_superadmin(SUPERADMIN_EMAIL, "operator")
    assert is_superadmin("other@x.com", "superadmin")
    assert not is_superadmin("other@x.com", "admin")
    assert not is_superadmin("other@x.com", "operator")


@pytest.mark.asyncio
async def test_send_desk_email_requires_key():
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        await send_desk_email(_Env(), {"subject": "s", "text": "t"})


@pytest.mark.asyncio
async def test_send_desk_email_posts_to_resend(monkeypatch):
    calls: list[tuple[str, dict]] = []

    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResp:
        calls.append((url, kwargs))
        return _FetchResp(200, {"id": "email_123"})

    monkeypatch.setattr(notify_mod, "fetch", fake_fetch)
    env = _Env(RESEND_API_KEY="re_test", RESEND_FROM="Desk <desk@example.com>")
    result = await send_desk_email(
        env, {"subject": "Hello", "text": "Body", "to": "ops@example.com"}
    )
    assert result == {"id": "email_123"}
    assert calls[0][0] == "https://api.resend.com/emails"
    headers = calls[0][1]["headers"]
    assert headers["Authorization"] == "Bearer re_test"
    # Never leak the key into body.
    body = json.loads(calls[0][1]["body"])
    assert body["from"] == "Desk <desk@example.com>"
    assert body["to"] == ["ops@example.com"]
    assert body["subject"] == "Hello"
    assert "re_test" not in json.dumps(body)


@pytest.mark.asyncio
async def test_send_desk_email_defaults_to_superadmin(monkeypatch):
    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResp:
        body = json.loads(kwargs["body"])
        assert body["to"] == [SUPERADMIN_EMAIL]
        return _FetchResp(200, {"id": "x"})

    monkeypatch.setattr(notify_mod, "fetch", fake_fetch)
    await send_desk_email(
        _Env(RESEND_API_KEY="k"), {"subject": "s", "text": "t"}
    )


@pytest.mark.asyncio
async def test_send_desk_email_raises_on_error_payload(monkeypatch):
    async def fake_fetch(url: str, **kwargs: Any) -> _FetchResp:
        return _FetchResp(422, {"message": "invalid from"})

    monkeypatch.setattr(notify_mod, "fetch", fake_fetch)
    with pytest.raises(RuntimeError, match="invalid from"):
        await send_desk_email(
            _Env(RESEND_API_KEY="k"), {"subject": "s", "text": "t"}
        )
