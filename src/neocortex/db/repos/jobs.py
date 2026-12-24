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

from sqlalchemy import select, update

from neocortex.db.models import Job
from neocortex.db.session import Database, row_to_dict
from neocortex.jobs.schemas import JobPayloadColumn
from neocortex.obs import error_text


# An active row older than this is treated as dead, so a run that never
# reported back cannot block its campaign forever.
ACTIVE_JOB_MAX_AGE = timedelta(hours=2)


def active_job_cutoff() -> str:
    return (datetime.now(timezone.utc) - ACTIVE_JOB_MAX_AGE).isoformat()


def _job_dict(row: Job) -> dict[str, Any]:
    data = row_to_dict(row)
    payload_json = data.pop("payload_json", "{}")
    if not payload_json:
        data["payload"] = {}
        return data
    parsed = json.loads(payload_json)
    if isinstance(parsed, dict):
        payload = JobPayloadColumn.model_validate(parsed)
        data["payload"] = payload.model_dump()
    else:
        data["payload"] = parsed
    return data


class JobsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        to "": that is the schema convention, and NULL must not be written.
        """
        job_id = id or uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                Job(
                    id=job_id,
                    type=type,
                    status="queued",
                    entity_type=entity_type,
                    entity_id=entity_id,
                    workflow_instance_id=workflow_instance_id,
                    payload_json=json.dumps(payload or {}),
                    error="",
                    created_at=now,
                    updated_at=now,
                )
            )
        return job_id

    async def get(self, job_id: str) -> dict[str, Any] | None:
        """Fetch a job row by id as a plain dict, or None if it doesn't exist.

        `payload_json` is parsed back into a Python dict under a `payload`
        key; the raw `payload_json` string is not included in the returned
        dict (callers should use `payload`, not re-parse it themselves).
        """
        with self._db.session() as session:
            row = session.scalars(select(Job).where(Job.id == job_id)).first()
            return _job_dict(row) if row is not None else None

    async def find_active(
        self, *, type: str, entity_type: str, entity_id: str
    ) -> dict[str, Any] | None:
        """Newest queued/running job for an entity, ignoring dead rows."""
        with self._db.session() as session:
            row = session.scalars(
                select(Job)
                .where(
                    Job.entity_type == entity_type,
                    Job.entity_id == entity_id,
                    Job.type == type,
                    Job.status.in_(("queued", "running")),
                    Job.created_at >= active_job_cutoff(),
                )
                .order_by(Job.created_at.desc())
                .limit(1)
            ).first()
            return _job_dict(row) if row is not None else None

    async def start_workflow(self, job_id: str, binding: Any, params: dict) -> None:
        """Start `binding`'s Workflow for this job. `job_id` is passed along so
        the Workflow records its own final status. `running` is written first:
        a fast Workflow may finish before `create()` returns here."""
        await self.update_status(job_id, "running")
        try:
            instance = await binding.create({"params": {**params, "job_id": job_id}})
        except Exception as exc:
            await self.update_status(
                job_id, "failed", error=f"Could not start workflow: {error_text(exc)}"[:500]
            )
            raise
        await self.set_workflow_instance(job_id, str(getattr(instance, "id", instance)))

    async def set_workflow_instance(self, job_id: str, workflow_instance_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(workflow_instance_id=workflow_instance_id, updated_at=now)
            )

    async def update_status(self, job_id: str, status: str, error: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(status=status, error=error, updated_at=now)
            )
