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
