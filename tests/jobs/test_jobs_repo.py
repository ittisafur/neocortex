"""Tests for `neocortex.db.repos.jobs.JobsRepo` against a hand-written
`FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js` imports.

Mirrors the `FakeD1` style in `tests/llm/test_budget.py`: a minimal
in-memory stand-in implementing just enough of `all`/`first`/`run` to serve
the exact queries `JobsRepo` issues against the `jobs` table. Crucially,
this fake also asserts no `None` is ever passed as a bind param — mirroring
the guard `neocortex.db.d1.D1._prepare` enforces for real, so a regression in
`JobsRepo` (accidentally defaulting an optional field to `None` instead of
`""`) fails loudly here instead of only at `pywrangler deploy` time.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest

from neocortex.db.repos.jobs import JobsRepo


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, (
                f"FakeD1 received None at position {i} for SQL: {sql!r} — "
                "this would raise D1Error against the real D1 binding "
                "(see neocortex.db.d1 module docstring)."
            )

    async def run(self, sql: str, *params: Any) -> dict:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()

        if normalized.startswith("INSERT INTO JOBS"):
            (
                job_id,
                type_,
                entity_type,
                entity_id,
                workflow_instance_id,
                payload_json,
                error,
                created_at,
                updated_at,
            ) = params
            self.rows[job_id] = {
                "id": job_id,
                "type": type_,
                "status": "queued",
                "entity_type": entity_type,
                "entity_id": entity_id,
                "workflow_instance_id": workflow_instance_id,
                "payload_json": payload_json,
                "error": error,
                "created_at": created_at,
                "updated_at": updated_at,
            }
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE JOBS SET WORKFLOW_INSTANCE_ID"):
            workflow_instance_id, updated_at, job_id = params
            row = self.rows[job_id]
            row["workflow_instance_id"] = workflow_instance_id
            row["updated_at"] = updated_at
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE JOBS SET STATUS"):
            status, error, updated_at, job_id = params
            row = self.rows[job_id]
            row["status"] = status
            row["error"] = error
            row["updated_at"] = updated_at
            return {"changes": 1, "last_row_id": None}

        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT * FROM JOBS WHERE ID"):
            (job_id,) = params
            row = self.rows.get(job_id)
            return dict(row) if row else None
        raise NotImplementedError(f"FakeD1.first doesn't know how to handle: {sql!r}")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        raise NotImplementedError("JobsRepo never calls db.all()")


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_with_queued_status():
    db = FakeD1()
    repo = JobsRepo(db)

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
    db = FakeD1()
    repo = JobsRepo(db)

    job_id = await repo.create(id="explicit-id", type="autopilot", payload={"foo": "bar"})

    assert job_id == "explicit-id"
    assert json.loads(db.rows["explicit-id"]["payload_json"]) == {"foo": "bar"}


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_job():
    db = FakeD1()
    repo = JobsRepo(db)

    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_get_parses_payload_json_into_a_payload_dict():
    db = FakeD1()
    repo = JobsRepo(db)
    job_id = await repo.create(type="spike", payload={"a": 1})

    job = await repo.get(job_id)

    assert job is not None
    assert job["payload"] == {"a": 1}
    assert "payload_json" not in job
    assert job["type"] == "spike"
    assert job["status"] == "queued"


@pytest.mark.asyncio
async def test_set_workflow_instance_updates_the_row():
    db = FakeD1()
    repo = JobsRepo(db)
    job_id = await repo.create(type="spike")

    await repo.set_workflow_instance(job_id, "wf-instance-123")

    job = await repo.get(job_id)
    assert job["workflow_instance_id"] == "wf-instance-123"


@pytest.mark.asyncio
async def test_update_status_updates_status_and_error():
    db = FakeD1()
    repo = JobsRepo(db)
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
async def test_full_round_trip_create_set_workflow_instance_update_status():
    db = FakeD1()
    repo = JobsRepo(db)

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
