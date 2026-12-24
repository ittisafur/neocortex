"""Repo for the `recordings` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertRecording`/`listRecordings`).
R2 upload itself stays in the HTTP layer — this repo only owns the D1
metadata rows written after `POST /internal/recordings` lands a tape.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from neocortex.db.models import Recording
from neocortex.db.session import Database, row_to_dict


class RecordingsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        with self._db.session() as session:
            session.add(
                Recording(
                    id=recording_id,
                    room=room,
                    phone=phone,
                    kind=kind,
                    r2_key=r2_key,
                    created_at=now,
                )
            )
        created = await self.get(recording_id)
        assert created is not None
        return created

    async def get(self, recording_id: str) -> dict[str, Any] | None:
        if not isinstance(recording_id, str):
            return None
        with self._db.session() as session:
            row = session.scalars(
                select(Recording).where(Recording.id == recording_id)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def list(
        self, *, room: str = "", phone: str = "", limit: int = 20
    ) -> list[dict[str, Any]]:
        """Filter by `room` (preferred) or `phone`; otherwise newest `limit`."""
        with self._db.session() as session:
            stmt = select(Recording).order_by(Recording.created_at.desc())
            if room:
                stmt = stmt.where(Recording.room == room)
            elif phone:
                stmt = stmt.where(Recording.phone == phone).limit(limit)
            else:
                stmt = stmt.limit(limit)
            rows = session.scalars(stmt).all()
            return [row_to_dict(row) for row in rows]
