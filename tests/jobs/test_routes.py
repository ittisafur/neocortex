"""Tests for `neocortex.jobs.routes.handle()` dispatch logic.

Uses a fake `env` exposing:
  - `env.DB`: a raw-binding-level fake D1 (`.prepare(sql).bind(*p)` ->
    `.run()`/`.first()`), so these tests exercise the real `neocortex.db.d1.D1`
    wrapper too (including its None-param guard), not just `JobsRepo`.
  - `env.SPIKE_WORKFLOW`: a fake Workflow binding whose `.create()` returns a
    fake instance with `.id`, and whose `.get(id)` returns a fake instance
    whose `.status()` returns a `.to_py()`-able object — mirroring the
    Pyodide JsProxy shape the real Workflows RPC binding returns (see the
    module docstring in `neocortex.jobs.routes` and the caller's notes on the
    Workflows JS API).

No real network/Cloudflare calls — see `tests/jobs/conftest.py` for why
`workers` itself must be faked for this module's import to succeed at all
outside a Pyodide runtime.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location("neocortex_test_db_support_jobs_routes", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


class _FakeD1Binding:
    """Raw-binding-level fake for `env.DB`, rebuilt on sqlite + make_binding."""

    def __init__(self) -> None:
        engine = _support.make_engine()
        self._inner = _support.make_binding(engine)
        self.sqlalchemy_engine = engine
        self._conn = self._inner._conn
        self.rows = _support.SqliteTableMap(self._conn, "jobs")

    def prepare(self, sql: str):
        return self._inner.prepare(sql)


class _FakeStatusResult:
    """Mimics a Pyodide JsProxy with a `.to_py()` method, as returned by
    the real `await instance.status()` RPC call."""

    def __init__(self, data: dict) -> None:
        self._data = data

    def to_py(self) -> dict:
        return self._data


class _FakeWorkflowInstance:
    def __init__(self, instance_id: str, status_data: dict | None = None, raise_on_status: bool = False) -> None:
        self.id = instance_id
        self._status_data = status_data or {"status": "running"}
        self._raise_on_status = raise_on_status

    async def status(self) -> _FakeStatusResult:
        if self._raise_on_status:
            raise RuntimeError("simulated Workflows API hiccup")
        return _FakeStatusResult(self._status_data)


class _FakeWorkflowBinding:
    """Fake for `env.SPIKE_WORKFLOW` — `.create()` -> new instance with
    `.id`; `.get(id)` -> a previously-created (or pre-seeded) instance."""

    def __init__(self) -> None:
        self._next = 0
        self.instances: dict[str, _FakeWorkflowInstance] = {}

    async def create(self) -> _FakeWorkflowInstance:
        self._next += 1
        instance_id = f"wf-instance-{self._next}"
        instance = _FakeWorkflowInstance(instance_id)
        self.instances[instance_id] = instance
        return instance

    async def get(self, instance_id: str) -> _FakeWorkflowInstance:
        return self.instances[instance_id]


class _FakeRequest:
    def __init__(self, headers: dict | None = None) -> None:
        self.headers = headers or {}


class _FakeEnv:
    def __init__(self) -> None:
        self.DB = _FakeD1Binding()
        self.SPIKE_WORKFLOW = _FakeWorkflowBinding()
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth_headers(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_handle_returns_none_for_unowned_path():
    env = _FakeEnv()
    other = await handle(_FakeRequest(), env, "/api/other/thing", "GET")
    assert other.status == 404
    assert json.loads(other.body) == {"error": "not found", "path": "/api/other/thing"}
    empty = await handle(_FakeRequest(), env, "/api/jobs/", "GET")  # empty id
    assert empty.status == 404
    assert json.loads(empty.body) == {"error": "not found", "path": "/api/jobs/"}
    deeper = await handle(_FakeRequest(), env, "/api/jobs/abc/extra", "GET")  # deeper subpath
    assert deeper.status == 404
    assert json.loads(deeper.body) == {
        "error": "not found",
        "path": "/api/jobs/abc/extra",
    }


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = _FakeEnv()
    response = await handle(_FakeRequest(), env, "/api/jobs/spike", "POST")
    assert response is not None
    assert response.status == 401


@pytest.mark.asyncio
async def test_post_jobs_spike_happy_path():
    env = _FakeEnv()

    response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, "/api/jobs/spike", "POST"
    )

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["ok"] is True
    assert "job_id" in body and len(body["job_id"]) == 32
    assert body["workflow_instance_id"] == "wf-instance-1"

    # The job row and the Workflow instance are actually linked.
    row = env.DB.rows[body["job_id"]]
    assert row["workflow_instance_id"] == "wf-instance-1"
    assert row["status"] == "running"


@pytest.mark.asyncio
async def test_get_job_happy_path_refreshes_live_status():
    env = _FakeEnv()
    post_response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, "/api/jobs/spike", "POST"
    )
    job_id = json.loads(post_response.body)["job_id"]

    # The live Workflow has since completed.
    workflow_instance_id = env.DB.rows[job_id]["workflow_instance_id"]
    env.SPIKE_WORKFLOW.instances[workflow_instance_id] = _FakeWorkflowInstance(
        workflow_instance_id, status_data={"status": "complete", "output": {"ok": True}}
    )

    response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/jobs/{job_id}", "GET"
    )

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["ok"] is True
    job = body["job"]  # the dashboard reads `res.job`
    assert job["id"] == job_id
    assert job["type"] == "spike"
    assert job["status"] == "completed"
    assert job["workflow_instance_id"] == workflow_instance_id
    assert job["payload"] == {}

    # The DB row was persisted with the refreshed status too.
    assert env.DB.rows[job_id]["status"] == "completed"


@pytest.mark.asyncio
async def test_get_job_404_for_unknown_id():
    env = _FakeEnv()

    response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, "/api/jobs/does-not-exist", "GET"
    )

    assert response is not None
    assert response.status == 404
    body = json.loads(response.body)
    assert body["error"] == "not found"


@pytest.mark.asyncio
async def test_get_job_falls_back_to_db_status_when_live_call_raises():
    env = _FakeEnv()
    post_response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, "/api/jobs/spike", "POST"
    )
    job_id = json.loads(post_response.body)["job_id"]

    workflow_instance_id = env.DB.rows[job_id]["workflow_instance_id"]
    env.SPIKE_WORKFLOW.instances[workflow_instance_id] = _FakeWorkflowInstance(
        workflow_instance_id, raise_on_status=True
    )

    response = await handle(
        _FakeRequest(headers=_auth_headers(env)), env, f"/api/jobs/{job_id}", "GET"
    )

    # Never a 500 — falls back to the DB's last-known status ("running",
    # set by the POST /api/jobs/spike handler).
    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["ok"] is True
    assert body["job"]["status"] == "running"
