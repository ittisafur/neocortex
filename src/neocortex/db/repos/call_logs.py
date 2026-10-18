"""Repo for the `call_logs` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`logCall`/`listCalls`/
`getCallById`/`getCallByRoom`/`setCallOutcome`), adapted to this schema's
"never NULL" convention (optional strings default to `""`, duration to `0`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class CallLogsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        phone_number: str,
        outcome: str = "",
        reason: str = "",
        duration_seconds: int = 0,
        lead_name: str = "",
        transcript: str = "",
        room: str = "",
    ) -> dict[str, Any]:
        """Insert a call log row (`POST /internal/calls`). Returns the row."""
        call_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO call_logs (
                id, phone_number, lead_name, outcome, reason,
                duration_seconds, timestamp, transcript, room
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            call_id,
            phone_number,
            lead_name,
            outcome,
            reason,
            duration_seconds,
            now,
            transcript,
            room,
        )
        created = await self.get(call_id)
        assert created is not None
        return created

    async def get(self, call_id: str) -> dict[str, Any] | None:
        return await self._db.first("SELECT * FROM call_logs WHERE id = ?", call_id)

    async def get_by_room(self, room: str) -> dict[str, Any] | None:
        return await self._db.first(
            """
            SELECT * FROM call_logs
            WHERE room = ?
            ORDER BY timestamp DESC LIMIT 1
            """,
            room,
        )

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        return await self._db.all(
            """
            SELECT * FROM call_logs
            ORDER BY timestamp DESC LIMIT ? OFFSET ?
            """,
            limit,
            offset,
        )

    async def set_outcome(self, call_id: str, *, outcome: str, reason: str) -> None:
        await self._db.run(
            "UPDATE call_logs SET outcome = ?, reason = ? WHERE id = ?",
            outcome,
            reason,
            call_id,
        )

    async def complete_by_room(
        self,
        room: str,
        *,
        phone_number: str,
        lead_name: str = "",
        outcome: str = "",
        reason: str = "",
        duration_seconds: int = 0,
        transcript: str = "",
    ) -> dict[str, Any]:
        """Update the open row for `room`, or insert if none exists.

        Used when the agent finishes (or operator drops) so the provisional
        dialing row seeded at dispatch becomes the final call log entry.
        """
        existing = await self.get_by_room(room) if room else None
        open_row = existing and not str(existing.get("outcome") or "").strip()
        if existing and open_row:
            await self._db.run(
                """
                UPDATE call_logs SET
                    phone_number = ?,
                    lead_name = ?,
                    outcome = ?,
                    reason = ?,
                    duration_seconds = ?,
                    transcript = ?
                WHERE id = ?
                """,
                phone_number or existing.get("phone_number") or "",
                lead_name or existing.get("lead_name") or "",
                outcome,
                reason,
                duration_seconds,
                transcript,
                existing["id"],
            )
            updated = await self.get(existing["id"])
            assert updated is not None
            return updated
        return await self.create(
            phone_number=phone_number,
            lead_name=lead_name,
            outcome=outcome,
            reason=reason,
            duration_seconds=duration_seconds,
            transcript=transcript,
            room=room,
        )
