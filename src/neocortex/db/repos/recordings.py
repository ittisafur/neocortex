"""Repo for the `recordings` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertRecording`/`listRecordings`).
R2 upload itself stays in the HTTP layer — this repo only owns the D1
metadata rows written after `POST /internal/recordings` lands a tape.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class RecordingsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        room: str,
        kind: str,
        r2_key: str,
        phone: str = "",
    ) -> dict[str, Any]:
        recording_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO recordings (id, room, phone, kind, r2_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            recording_id,
            room,
            phone,
            kind,
            r2_key,
            now,
        )
        created = await self.get(recording_id)
        assert created is not None
        return created

    async def get(self, recording_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM recordings WHERE id = ?", recording_id
        )

    async def list(
        self, *, room: str = "", phone: str = "", limit: int = 20
    ) -> list[dict[str, Any]]:
        """Filter by `room` (preferred) or `phone`; otherwise newest `limit`."""
        if room:
            return await self._db.all(
                """
                SELECT * FROM recordings
                WHERE room = ?
                ORDER BY created_at DESC
                """,
                room,
            )
        if phone:
            return await self._db.all(
                """
                SELECT * FROM recordings
                WHERE phone = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                phone,
                limit,
            )
        return await self._db.all(
            """
            SELECT * FROM recordings
            ORDER BY created_at DESC
            LIMIT ?
            """,
            limit,
        )
