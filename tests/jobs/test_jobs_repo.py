"""Tests for `neocortex.db.repos.jobs.JobsRepo` against a sqlite-backed
Database. The fake DB is built with `tests.db.support.make_engine` so the
repo exercises the real ORM path.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.session import Database

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_jobs_repo", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)
SqliteTableMap = _support.SqliteTableMap
make_binding = _support.make_binding
make_engine = _support.make_engine


@pytest.fixture
def d1_worker_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    js = types.ModuleType("js")

    class JSON:
        @staticmethod
        def parse(payload: str) -> Any:
            if payload == "null":
                return _support.JS_NULL
            return json.loads(payload)

    js.JSON = JSON
    monkeypatch.setitem(sys.modules, "js", js)
    pyodide = sys.modules.get("pyodide") or types.ModuleType("pyodide")
    ffi = types.ModuleType("pyodide.ffi")

    def run_sync(coro: Any) -> Any:
        try:
            coro.send(None)
        except StopIteration as exc:
            return exc.value
        raise RuntimeError("D1 coroutine did not complete synchronously")

    ffi.run_sync = run_sync
    pyodide.ffi = ffi
    monkeypatch.setitem(sys.modules, "pyodide", pyodide)
    monkeypatch.setitem(sys.modules, "pyodide.ffi", ffi)


class FakeDb:
    """sqlite stand-in exposing `.rows` the way the old FakeD1 tests read jobs."""

    def __init__(self) -> None:
        self._engine = make_engine()
        self._binding = make_binding(self._engine)
        self._conn = self._binding._conn
        self.rows = SqliteTableMap(self._conn, "jobs")
        self.database = Database(self._binding)


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_with_queued_status():
    db = FakeDb()
    repo = JobsRepo(db.database)

    job_id = await repo.create(type="spike")

    assert len(job_id) == 32  # uuid4().hex
    row = db.rows[job_id]
    assert row["type"] == "spike"
    assert row["status"] == "queued"
    assert row["entity_type"] == ""
    assert row["entity_id"] == ""
    assert row["workflow_instance_id"] == ""
    assert row["error"] == ""
    assert json.loads(row["payload_json"]) == {}
    # created_at/updated_at parse back as real ISO timestamps.
    datetime.fromisoformat(row["created_at"])
    datetime.fromisoformat(row["updated_at"])


@pytest.mark.asyncio
async def test_create_accepts_an_explicit_id_and_payload():
    db = FakeDb()
    repo = JobsRepo(db.database)

    job_id = await repo.create(id="explicit-id", type="autopilot", payload={"foo": "bar"})

    assert job_id == "explicit-id"
    assert json.loads(db.rows["explicit-id"]["payload_json"]) == {"foo": "bar"}


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_job():
    db = FakeDb()
    repo = JobsRepo(db.database)

    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_get_parses_payload_json_into_a_payload_dict():
    db = FakeDb()
    repo = JobsRepo(db.database)
    job_id = await repo.create(type="spike", payload={"a": 1})

    job = await repo.get(job_id)

    assert job is not None
    assert job["payload"] == {"a": 1}
    assert "payload_json" not in job
    assert job["type"] == "spike"
    assert job["status"] == "queued"


@pytest.mark.asyncio
async def test_set_workflow_instance_updates_the_row():
    db = FakeDb()
    repo = JobsRepo(db.database)
    job_id = await repo.create(type="spike")

    await repo.set_workflow_instance(job_id, "wf-instance-123")

    job = await repo.get(job_id)
    assert job["workflow_instance_id"] == "wf-instance-123"


@pytest.mark.asyncio
async def test_update_status_updates_status_and_error():
    db = FakeDb()
    repo = JobsRepo(db.database)
    job_id = await repo.create(type="spike")

    await repo.update_status(job_id, "running")
    job = await repo.get(job_id)
    assert job["status"] == "running"
    assert job["error"] == ""

    await repo.update_status(job_id, "errored", error="boom")
    job = await repo.get(job_id)
    assert job["status"] == "errored"
    assert job["error"] == "boom"


@pytest.mark.asyncio
async def test_update_status_leaves_unrelated_job_untouched():
    db = FakeDb()
    repo = JobsRepo(db.database)
    job_id = await repo.create(id="j1", type="spike")
    other_id = await repo.create(id="j2", type="spike", payload={"keep": True})
    other_before = await repo.get(other_id)

    await repo.update_status(job_id, "running", error="working")
    await repo.set_workflow_instance(job_id, "wf-1")

    assert await repo.get(other_id) == other_before
    updated = await repo.get(job_id)
    assert updated is not None
    assert updated["status"] == "running"
    assert updated["workflow_instance_id"] == "wf-1"


@pytest.mark.asyncio
async def test_find_active_returns_the_newest_live_job():
    db = FakeDb()
    repo = JobsRepo(db.database)
    await repo.create(
        id="old",
        type="discover_campaign",
        entity_type="campaign",
        entity_id="c1",
    )
    older = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    db._conn.execute(
        "UPDATE jobs SET created_at = ? WHERE id = ?",
        (older, "old"),
    )
    await repo.create(
        id="new",
        type="discover_campaign",
        entity_type="campaign",
        entity_id="c1",
    )
    found = await repo.find_active(
        type="discover_campaign", entity_type="campaign", entity_id="c1"
    )
    assert found is not None
    assert found["id"] == "new"


@pytest.mark.asyncio
async def test_jobs_repo_reads_on_d1_dialect(d1_worker_runtime):
    binding = _support.make_d1_binding()
    repo = JobsRepo(Database(binding))
    job_id = await repo.create(id="d1-job", type="spike", payload={"keep": True})
    job = await repo.get(job_id)
    assert job is not None
    assert job["payload"] == {"keep": True}


@pytest.mark.asyncio
async def test_full_round_trip_create_set_workflow_instance_update_status():
    db = FakeDb()
    repo = JobsRepo(db.database)

    job_id = await repo.create(type="spike", entity_type="lead", entity_id="lead-1")
    await repo.set_workflow_instance(job_id, "wf-abc")
    await repo.update_status(job_id, "running")

    job = await repo.get(job_id)
    assert job["id"] == job_id
    assert job["type"] == "spike"
    assert job["entity_type"] == "lead"
    assert job["entity_id"] == "lead-1"
    assert job["workflow_instance_id"] == "wf-abc"
    assert job["status"] == "running"
