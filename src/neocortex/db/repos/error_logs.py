"""Repo for the `error_logs` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`logError`/`listErrors`) —
message/detail truncation matches the source (500 / 2000 chars).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class ErrorLogsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        source: str,
        message: str,
        detail: str = "",
        level: str = "error",
    ) -> dict[str, Any]:
        log_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO error_logs (id, source, level, message, detail, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            log_id,
            source,
            level,
            message[:500],
            (detail or "")[:2000],
            now,
        )
        row = await self._db.first("SELECT * FROM error_logs WHERE id = ?", log_id)
        assert row is not None
        return row

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        return await self._db.all(
            """
            SELECT * FROM error_logs
            ORDER BY timestamp DESC LIMIT ? OFFSET ?
            """,
            limit,
            offset,
        )
