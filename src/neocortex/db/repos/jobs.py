"""Repo for the `jobs` table. See `infra/migrations/0001_init.sql` for schema.

`jobs` is the generic harness any domain module (spike today; Atlas/Scout/
Voice later) uses to kick off a Cloudflare Workflow and let callers poll its
status via a stable id — see `neocortex.jobs.routes` for the HTTP surface
built on top of this repo.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from neocortex.db.d1 import D1


# An active row older than this is treated as dead, so a run that never
# reported back cannot block its campaign forever.
ACTIVE_JOB_MAX_AGE = timedelta(hours=2)


def active_job_cutoff() -> str:
    return (datetime.now(timezone.utc) - ACTIVE_JOB_MAX_AGE).isoformat()


class JobsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        id: str | None = None,
        type: str,
        entity_type: str = "",
        entity_id: str = "",
        workflow_instance_id: str = "",
        payload: dict | None = None,
    ) -> str:
        """Insert a new job row with status="queued". Generates a uuid4 hex
        id if `id` is not given. Returns the job id.

        `entity_type`/`entity_id`/`workflow_instance_id`/`error` all default
        to "" rather than None: binding a Python None into D1 currently
        raises D1Error (see neocortex.db.d1 — a confirmed workers-py + D1 FFI
        bug, not a bug in this method).
        """
        job_id = id or uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO jobs
                (id, type, status, entity_type, entity_id, workflow_instance_id,
                 payload_json, error, created_at, updated_at)
            VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)
            """,
            job_id,
            type,
            entity_type,
            entity_id,
            workflow_instance_id,
            json.dumps(payload or {}),
            "",
            now,
            now,
        )
        return job_id

    async def get(self, job_id: str) -> dict[str, Any] | None:
        """Fetch a job row by id as a plain dict, or None if it doesn't exist.

        `payload_json` is parsed back into a Python dict under a `payload`
        key; the raw `payload_json` string is not included in the returned
        dict (callers should use `payload`, not re-parse it themselves).
        """
        row = await self._db.first("SELECT * FROM jobs WHERE id = ?", job_id)
        if row is None:
            return None
        payload_json = row.pop("payload_json", "{}")
        row["payload"] = json.loads(payload_json) if payload_json else {}
        return row

    async def find_active(
        self, *, type: str, entity_type: str, entity_id: str
    ) -> dict[str, Any] | None:
        """Newest queued/running job for an entity, ignoring dead rows."""
        row = await self._db.first(
            """
            SELECT id FROM jobs
            WHERE entity_type = ? AND entity_id = ? AND type = ?
              AND status IN ('queued', 'running') AND created_at >= ?
            ORDER BY created_at DESC LIMIT 1
            """,
            entity_type,
            entity_id,
            type,
            active_job_cutoff(),
        )
        return await self.get(row["id"]) if row else None

    async def start_workflow(self, job_id: str, binding: Any, params: dict) -> None:
        """Start `binding`'s Workflow for this job. `job_id` is passed along so
        the Workflow records its own final status. `running` is written first:
        a fast Workflow may finish before `create()` returns here."""
        await self.update_status(job_id, "running")
        try:
            instance = await binding.create({"params": {**params, "job_id": job_id}})
        except Exception as exc:
            await self.update_status(
                job_id, "failed", error=f"Could not start workflow: {exc}"[:500]
            )
            raise
        await self.set_workflow_instance(job_id, str(getattr(instance, "id", instance)))

    async def set_workflow_instance(self, job_id: str, workflow_instance_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE jobs SET workflow_instance_id = ?, updated_at = ? WHERE id = ?",
            workflow_instance_id,
            now,
            job_id,
        )

    async def update_status(self, job_id: str, status: str, error: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            status,
            error,
            now,
            job_id,
        )
