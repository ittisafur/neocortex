"""Tests for `neocortex.auth.middleware` machine + operator auth gates."""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.auth.middleware import machine_auth_ok, require_operator_auth


class FakeRequest:
    def __init__(self, headers: dict | None = None) -> None:
        self.headers = headers or {}


class FakeEnv:
    def __init__(
        self,
        *,
        agent_token: str = "test-agent-token",
        scout_token: str = "",
        db: Any = None,
    ) -> None:
        self.AGENT_API_TOKEN = agent_token
        self.SCOUT_API_TOKEN = scout_token
        if db is not None:
            self.DB = db


def test_machine_auth_ok_with_agent_bearer():
    env = FakeEnv()
    req = FakeRequest(headers={"authorization": f"Bearer {env.AGENT_API_TOKEN}"})
    assert machine_auth_ok(req, env) is True


def test_machine_auth_ok_with_scout_bearer():
    env = FakeEnv(scout_token="scout-secret")
    req = FakeRequest(headers={"authorization": "Bearer scout-secret"})
    assert machine_auth_ok(req, env) is True


def test_machine_auth_ok_rejects_missing_or_wrong_token():
    env = FakeEnv()
    assert machine_auth_ok(FakeRequest(), env) is False
    assert machine_auth_ok(FakeRequest(headers={"authorization": "Bearer wrong"}), env) is False


@pytest.mark.asyncio
async def test_require_operator_auth_allows_agent_bearer():
    env = FakeEnv()
    req = FakeRequest(headers={"authorization": f"Bearer {env.AGENT_API_TOKEN}"})
    assert await require_operator_auth(req, env) is None


@pytest.mark.asyncio
async def test_require_operator_auth_returns_401_without_credentials():
    env = FakeEnv()
    denied = await require_operator_auth(FakeRequest(), env)
    assert denied is not None
    assert denied.status == 401
