"""Repo for the `call_tasks` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/call-tasks.ts` (`createCallTask`/`getCallTask`/
`listCallTasks`/`updateCallTask`/`findCallTaskByPhone`), adapted to this
schema's "never NULL" convention. Adds `business_id` (Scout handoff join
key) which sales-agent did not have — see the migration header.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import select, update

from neocortex.db.models import CallTask
from neocortex.db.session import Database, row_to_dict
from neocortex.schemas import load_json_column

_JSON_FIELDS = ("pain_points", "qualification_questions")
_JSON_VALUE = TypeAdapter(Any)


def _map_row(row: CallTask | dict[str, Any]) -> dict[str, Any]:
    """Parse `*_json` columns into Python values under bare names."""
    mapped = row_to_dict(row) if not isinstance(row, dict) else dict(row)
    for field in _JSON_FIELDS:
        raw = mapped.pop(f"{field}_json", "[]")
        mapped[field] = [] if not raw else load_json_column(_JSON_VALUE, raw, [])
    return mapped


class CallTasksRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def create(
        self,
        *,
        phone: str,
        company_profile_id: str,
        lead_name: str = "",
        company_name: str = "",
        business_id: str = "",
        call_opener: str = "",
        messaging_angle: str = "",
        pain_points: list | None = None,
        qualification_questions: list | None = None,
        scout_handoff_id: str = "",
        scout_callback_url: str = "",
        scout_callback_secret: str = "",
        consent_ref: str = "",
    ) -> dict[str, Any]:
        """Insert a queued call task and return the created row via `get()`."""
        task_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                CallTask(
                    id=task_id,
                    phone=phone,
                    lead_name=lead_name,
                    company_name=company_name,
                    company_profile_id=company_profile_id,
                    business_id=business_id,
                    call_opener=call_opener,
                    messaging_angle=messaging_angle,
                    pain_points_json=json.dumps(pain_points or []),
                    qualification_questions_json=json.dumps(
                        qualification_questions or []
                    ),
                    scout_handoff_id=scout_handoff_id,
                    scout_callback_url=scout_callback_url,
                    scout_callback_secret=scout_callback_secret,
                    consent_ref=consent_ref,
                    status="queued",
                    room="",
                    outcome="",
                    error="",
                    created_at=now,
                    updated_at=now,
                )
            )
        created = await self.get(task_id)
        assert created is not None
        return created

    async def get(self, task_id: str) -> dict[str, Any] | None:
        if not isinstance(task_id, str):
            return None
        with self._db.session() as session:
            row = session.scalars(
                select(CallTask).where(CallTask.id == task_id)
            ).first()
            return _map_row(row) if row is not None else None

    async def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(CallTask).order_by(CallTask.created_at.desc()).limit(limit)
            ).all()
            return [_map_row(row) for row in rows]

    async def update(
        self,
        task_id: str,
        *,
        status: str | None = None,
        room: str | None = None,
        outcome: str | None = None,
        error: str | None = None,
        phone: str | None = None,
        lead_name: str | None = None,
        company_name: str | None = None,
        company_profile_id: str | None = None,
        call_opener: str | None = None,
        messaging_angle: str | None = None,
        pain_points: list | None = None,
        qualification_questions: list | None = None,
        consent_ref: str | None = None,
    ) -> dict[str, Any] | None:
        """Partial update (mirrors `updateCallTask`). Returns the refreshed
        row, or None if missing. Keyword absences keep the existing DB value
        — callers must not pass `None` intending "clear the field"; pass
        `""` instead (lists: pass `[]` to clear).
        """
        values: dict[str, Any] = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if status is not None:
            values["status"] = status
        if room is not None:
            values["room"] = room
        if outcome is not None:
            values["outcome"] = outcome
        if error is not None:
            values["error"] = error
        if phone is not None:
            values["phone"] = phone
        if lead_name is not None:
            values["lead_name"] = lead_name
        if company_name is not None:
            values["company_name"] = company_name
        if company_profile_id is not None:
            values["company_profile_id"] = company_profile_id
        if call_opener is not None:
            values["call_opener"] = call_opener
        if messaging_angle is not None:
            values["messaging_angle"] = messaging_angle
        if pain_points is not None:
            values["pain_points_json"] = json.dumps(pain_points)
        if qualification_questions is not None:
            values["qualification_questions_json"] = json.dumps(
                qualification_questions
            )
        if consent_ref is not None:
            values["consent_ref"] = consent_ref
        with self._db.session() as session:
            result = session.execute(
                update(CallTask).where(CallTask.id == task_id).values(**values)
            )
            if result.rowcount == 0:
                return None
        return await self.get(task_id)

    async def update_if_editable(
        self,
        task_id: str,
        **fields: Any,
    ) -> dict[str, Any] | None:
        """PATCH/cancel write: one UPDATE guarded by queued/failed status.

        Returns the refreshed row, or None if the task is missing or no
        longer editable (already claimed, done, or cancelled).
        """
        values: dict[str, Any] = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if "status" in fields and fields["status"] is not None:
            values["status"] = fields["status"]
        if "phone" in fields and fields["phone"] is not None:
            values["phone"] = fields["phone"]
        if "lead_name" in fields and fields["lead_name"] is not None:
            values["lead_name"] = fields["lead_name"]
        if "company_name" in fields and fields["company_name"] is not None:
            values["company_name"] = fields["company_name"]
        if "company_profile_id" in fields and fields["company_profile_id"] is not None:
            values["company_profile_id"] = fields["company_profile_id"]
        if "call_opener" in fields and fields["call_opener"] is not None:
            values["call_opener"] = fields["call_opener"]
        if "messaging_angle" in fields and fields["messaging_angle"] is not None:
            values["messaging_angle"] = fields["messaging_angle"]
        if "pain_points" in fields and fields["pain_points"] is not None:
            values["pain_points_json"] = json.dumps(fields["pain_points"])
        if (
            "qualification_questions" in fields
            and fields["qualification_questions"] is not None
        ):
            values["qualification_questions_json"] = json.dumps(
                fields["qualification_questions"]
            )
        if "consent_ref" in fields and fields["consent_ref"] is not None:
            values["consent_ref"] = fields["consent_ref"]
        with self._db.session() as session:
            result = session.execute(
                update(CallTask)
                .where(
                    CallTask.id == task_id,
                    CallTask.status.in_(("queued", "failed")),
                )
                .values(**values)
            )
            if result.rowcount == 0:
                return None
        return await self.get(task_id)

    async def claim_for_dial(self, task_id: str) -> dict[str, Any] | None:
        """Atomically move a queued/failed task to `dialing`.

        Returns the claimed row, or None if the task is missing or another
        worker already claimed it. One UPDATE ... WHERE so two workers
        cannot both dial the same task.
        """
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            result = session.execute(
                update(CallTask)
                .where(
                    CallTask.id == task_id,
                    CallTask.status.in_(("queued", "failed")),
                )
                .values(status="dialing", updated_at=now)
            )
            if result.rowcount == 0:
                return None
        return await self.get(task_id)

    async def find_by_phone(self, phone: str) -> dict[str, Any] | None:
        """Newest queued/dialing task for `phone` (inbound SIP match)."""
        with self._db.session() as session:
            row = session.scalars(
                select(CallTask)
                .where(
                    CallTask.phone == phone,
                    CallTask.status.in_(("queued", "dialing")),
                )
                .order_by(CallTask.created_at.desc())
                .limit(1)
            ).first()
            return _map_row(row) if row is not None else None
