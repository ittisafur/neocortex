"""Repo for the `error_logs` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`logError`/`listErrors`) —
message/detail truncation matches the source (500 / 2000 chars).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from neocortex.db.models import ErrorLog
from neocortex.db.session import Database, row_to_dict


class ErrorLogsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        with self._db.session() as session:
            session.add(
                ErrorLog(
                    id=log_id,
                    source=source,
                    level=level,
                    message=message[:500],
                    detail=(detail or "")[:2000],
                    timestamp=now,
                )
            )
        with self._db.session() as session:
            row = session.scalars(select(ErrorLog).where(ErrorLog.id == log_id)).first()
            assert row is not None
            return row_to_dict(row)

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        with self._db.session() as session:
            rows = session.scalars(
                select(ErrorLog)
                .order_by(ErrorLog.timestamp.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            return [row_to_dict(row) for row in rows]
