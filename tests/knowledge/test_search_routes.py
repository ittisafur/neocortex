"""Dispatch-level tests for `neocortex.knowledge.search_routes.handle` —
`POST /api/knowledge/search` and `POST /api/icps/generate`.

`search_knowledge`/`generate_icp` have their own full orchestration tests in
`test_search.py`/`test_icp_generation.py`; here we only exercise this
module's own dispatch/validation/error-mapping logic, so the underlying
functions are monkeypatched rather than driven through a real fake env.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

import neocortex.knowledge.search_routes as search_routes
from sqlite_fakes import KnowledgeSqlite
from support import call as handle


class FakeRequest:
    """Stand-in for `workers.Request` — just enough surface (`.json()`)
    for `search_routes`."""

    def __init__(self, body: Any = None, headers: dict | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


class _FakeEnv:
    def __init__(self) -> None:
        self.DB = KnowledgeSqlite()
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_unrecognized_path_falls_through_to_none():
    env = _FakeEnv()
    other = await handle(FakeRequest(), env, "/api/not-ours", "GET")
    assert other.status == 404
    profiles = await handle(FakeRequest(), env, "/api/profiles", "POST")
    assert profiles.status == 401
    search_get = await handle(FakeRequest(), env, "/api/knowledge/search", "GET")
    assert search_get.status == 404
    generate_get = await handle(FakeRequest(), env, "/api/icps/generate", "GET")
    assert generate_get.status == 401


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1", "question": "q"}),
        env,
        "/api/knowledge/search",
        "POST",
    )
    assert resp.status == 401


# --- POST /api/knowledge/search ----------------------------------------------


@pytest.mark.asyncio
async def test_search_happy_path(monkeypatch):
    async def fake_search_knowledge(env, profile_id, question, top_k=5):
        assert profile_id == "prof_1"
        assert question == "what are your hours?"
        assert top_k == 5
        return {"snippets": "We're open 9-5.", "hits": [{"text": "We're open 9-5.", "score": 1.0}]}

    monkeypatch.setattr(search_routes, "search_knowledge", fake_search_knowledge)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(
            body={"profile_id": "prof_1", "question": "what are your hours?"},
            headers=_auth_headers(env),
        ),
        env,
        "/api/knowledge/search",
        "POST",
    )

    assert resp.status == 200
    body = json.loads(resp.body)
    assert body["ok"] is True
    assert body["snippets"] == "We're open 9-5."
    assert len(body["hits"]) == 1


@pytest.mark.asyncio
async def test_search_passes_through_custom_top_k(monkeypatch):
    captured = {}

    async def fake_search_knowledge(env, profile_id, question, top_k=5):
        captured["top_k"] = top_k
        return {"snippets": "x", "hits": []}

    monkeypatch.setattr(search_routes, "search_knowledge", fake_search_knowledge)

    env = _FakeEnv()
    await handle(
        FakeRequest(
            body={"profile_id": "prof_1", "question": "q", "top_k": 12},
            headers=_auth_headers(env),
        ),
        env,
        "/api/knowledge/search",
        "POST",
    )

    assert captured["top_k"] == 12


@pytest.mark.asyncio
async def test_search_400_when_profile_id_missing():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"question": "what are your hours?"}, headers=_auth_headers(env)),
        env,
        "/api/knowledge/search",
        "POST",
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_search_400_when_question_missing():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1"}, headers=_auth_headers(env)),
        env,
        "/api/knowledge/search",
        "POST",
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_search_400_on_invalid_json_body():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body=None, headers=_auth_headers(env)),
        env,
        "/api/knowledge/search",
        "POST",
    )

    assert resp.status == 400


# --- POST /api/icps/generate --------------------------------------------------


@pytest.mark.asyncio
async def test_generate_icp_happy_path(monkeypatch):
    async def fake_generate_icp(env, *, profile_id, prompt, title=""):
        assert profile_id == "prof_1"
        assert prompt == "find me leads"
        return {"id": "icp_1", "profile_id": profile_id, "icp": {"target_industries": []}}

    monkeypatch.setattr(search_routes, "generate_icp", fake_generate_icp)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(
            body={"profile_id": "prof_1", "prompt": "find me leads"},
            headers=_auth_headers(env),
        ),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 201
    body = json.loads(resp.body)
    assert body["ok"] is True
    assert body["icp"]["id"] == "icp_1"


@pytest.mark.asyncio
async def test_generate_icp_400_when_profile_id_missing():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"prompt": "find me leads"}, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_generate_icp_400_when_prompt_missing():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1"}, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_generate_icp_400_on_invalid_json_body():
    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body=None, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_generate_icp_404_when_profile_not_found(monkeypatch):
    async def fake_generate_icp(env, *, profile_id, prompt, title=""):
        raise ValueError("profile not found")

    monkeypatch.setattr(search_routes, "generate_icp", fake_generate_icp)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(
            body={"profile_id": "does-not-exist", "prompt": "x"},
            headers=_auth_headers(env),
        ),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 404
    assert json.loads(resp.body)["error"] == "profile not found"


@pytest.mark.asyncio
async def test_generate_icp_list_profile_id_is_not_treated_as_found():
    db = KnowledgeSqlite()
    db.profiles["prof_1"] = {"id": "prof_1", "name": "Acme"}
    env = _FakeEnv()
    env.DB = db

    resp = await handle(
        FakeRequest(
            body={"profile_id": ["prof_1"], "prompt": "x"},
            headers=_auth_headers(env),
        ),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 500
    assert db.icps == {}


@pytest.mark.asyncio
async def test_generate_icp_500_on_other_value_error(monkeypatch):
    async def fake_generate_icp(env, *, profile_id, prompt, title=""):
        raise ValueError("ICP generation failed after repair: still garbage")

    monkeypatch.setattr(search_routes, "generate_icp", fake_generate_icp)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1", "prompt": "x"}, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 500
    assert "still garbage" in json.loads(resp.body)["error"]


@pytest.mark.asyncio
async def test_generate_icp_500_on_unexpected_exception(monkeypatch):
    async def fake_generate_icp(env, *, profile_id, prompt, title=""):
        raise RuntimeError("workers ai binding exploded")

    monkeypatch.setattr(search_routes, "generate_icp", fake_generate_icp)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1", "prompt": "x"}, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 500
    assert "workers ai binding exploded" in json.loads(resp.body)["error"]


@pytest.mark.asyncio
async def test_generate_icp_500_hides_sql_from_database_errors(monkeypatch):
    from sqlalchemy.exc import OperationalError

    leak = OperationalError(
        "SELECT secret_sql FROM provider_usage",
        {},
        Exception("D1 Worker query failed: D1_ERROR: no"),
    )

    async def fake_generate_icp(env, *, profile_id, prompt, title=""):
        raise leak

    monkeypatch.setattr(search_routes, "generate_icp", fake_generate_icp)

    env = _FakeEnv()
    resp = await handle(
        FakeRequest(body={"profile_id": "prof_1", "prompt": "x"}, headers=_auth_headers(env)),
        env,
        "/api/icps/generate",
        "POST",
    )

    assert resp.status == 500
    error = json.loads(resp.body)["error"]
    assert "D1 Worker query failed: D1_ERROR: no" in error
    assert "SELECT secret_sql" not in error
    assert "[SQL:" not in error
