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

from neocortex.db.d1 import D1

_JSON_FIELDS = ("pain_points", "qualification_questions")


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Parse `*_json` columns into Python lists under bare names."""
    mapped = dict(row)
    for field in _JSON_FIELDS:
        raw = mapped.pop(f"{field}_json", "[]")
        try:
            mapped[field] = json.loads(raw) if raw else []
        except (TypeError, ValueError):
            mapped[field] = []
    return mapped


class CallTasksRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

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
        await self._db.run(
            """
            INSERT INTO call_tasks (
                id, phone, lead_name, company_name, company_profile_id, business_id,
                call_opener, messaging_angle, pain_points_json,
                qualification_questions_json, scout_handoff_id, scout_callback_url,
                scout_callback_secret, consent_ref, status, room, outcome, error,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', '', '', '', ?, ?)
            """,
            task_id,
            phone,
            lead_name,
            company_name,
            company_profile_id,
            business_id,
            call_opener,
            messaging_angle,
            json.dumps(pain_points or []),
            json.dumps(qualification_questions or []),
            scout_handoff_id,
            scout_callback_url,
            scout_callback_secret,
            consent_ref,
            now,
            now,
        )
        created = await self.get(task_id)
        assert created is not None
        return created

    async def get(self, task_id: str) -> dict[str, Any] | None:
        row = await self._db.first("SELECT * FROM call_tasks WHERE id = ?", task_id)
        return _map_row(row) if row else None

    async def list(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self._db.all(
            "SELECT * FROM call_tasks ORDER BY created_at DESC LIMIT ?", limit
        )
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
        existing = await self.get(task_id)
        if existing is None:
            return None
        patch = {
            "status": status if status is not None else existing["status"],
            "room": room if room is not None else existing["room"],
            "outcome": outcome if outcome is not None else existing["outcome"],
            "error": error if error is not None else existing["error"],
            "phone": phone if phone is not None else existing["phone"],
            "lead_name": lead_name if lead_name is not None else existing["lead_name"],
            "company_name": (
                company_name if company_name is not None else existing["company_name"]
            ),
            "company_profile_id": (
                company_profile_id
                if company_profile_id is not None
                else existing["company_profile_id"]
            ),
            "call_opener": (
                call_opener if call_opener is not None else existing["call_opener"]
            ),
            "messaging_angle": (
                messaging_angle
                if messaging_angle is not None
                else existing["messaging_angle"]
            ),
            "pain_points": (
                pain_points if pain_points is not None else existing["pain_points"]
            ),
            "qualification_questions": (
                qualification_questions
                if qualification_questions is not None
                else existing["qualification_questions"]
            ),
            "consent_ref": (
                consent_ref if consent_ref is not None else existing["consent_ref"]
            ),
        }
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            UPDATE call_tasks
            SET status = ?, room = ?, outcome = ?, error = ?,
                phone = ?, lead_name = ?, company_name = ?,
                company_profile_id = ?, call_opener = ?, messaging_angle = ?,
                pain_points_json = ?, qualification_questions_json = ?,
                consent_ref = ?, updated_at = ?
            WHERE id = ?
            """,
            patch["status"],
            patch["room"],
            patch["outcome"],
            patch["error"],
            patch["phone"],
            patch["lead_name"],
            patch["company_name"],
            patch["company_profile_id"],
            patch["call_opener"],
            patch["messaging_angle"],
            json.dumps(patch["pain_points"]),
            json.dumps(patch["qualification_questions"]),
            patch["consent_ref"],
            now,
            task_id,
        )
        return await self.get(task_id)

    async def find_by_phone(self, phone: str) -> dict[str, Any] | None:
        """Newest queued/dialing task for `phone` (inbound SIP match)."""
        row = await self._db.first(
            """
            SELECT * FROM call_tasks
            WHERE phone = ? AND status IN ('queued', 'dialing')
            ORDER BY created_at DESC LIMIT 1
            """,
            phone,
        )
        return _map_row(row) if row else None
