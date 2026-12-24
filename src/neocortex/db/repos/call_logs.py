"""Repo for the `call_logs` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`logCall`/`listCalls`/
`getCallById`/`getCallByRoom`/`setCallOutcome`), adapted to this schema's
"never NULL" convention (optional strings default to `""`, duration to `0`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from neocortex.db.models import CallLog
from neocortex.db.session import Database, row_to_dict


class CallLogsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        with self._db.session() as session:
            session.add(
                CallLog(
                    id=call_id,
                    phone_number=phone_number,
                    lead_name=lead_name,
                    outcome=outcome,
                    reason=reason,
                    duration_seconds=duration_seconds,
                    timestamp=now,
                    transcript=transcript,
                    room=room,
                )
            )
        created = await self.get(call_id)
        assert created is not None
        return created

    async def get(self, call_id: str) -> dict[str, Any] | None:
        if not isinstance(call_id, str):
            return None
        with self._db.session() as session:
            row = session.scalars(select(CallLog).where(CallLog.id == call_id)).first()
            return row_to_dict(row) if row is not None else None

    async def get_by_room(self, room: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(CallLog)
                .where(CallLog.room == room)
                .order_by(CallLog.timestamp.desc())
                .limit(1)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def called_since(self, phone_number: str, since_iso: str) -> bool:
        """Whether a real call to this number was placed at or after `since_iso`."""
        with self._db.session() as session:
            row = session.execute(
                select(CallLog.id)
                .where(
                    CallLog.phone_number == phone_number,
                    CallLog.timestamp >= since_iso,
                    CallLog.room.like("call-%"),
                )
                .limit(1)
            ).first()
            return row is not None

    async def list_by_rooms(self, rooms: list[str]) -> dict[str, dict[str, Any]]:
        """Newest call log per room. Chunks `IN` lists under D1's 100-param cap."""
        wanted = [room for room in rooms if room]
        if not wanted:
            return {}
        newest: dict[str, dict[str, Any]] = {}
        chunk_size = 90
        with self._db.session() as session:
            for start in range(0, len(wanted), chunk_size):
                chunk = wanted[start : start + chunk_size]
                rows = session.scalars(
                    select(CallLog)
                    .where(CallLog.room.in_(chunk))
                    .order_by(CallLog.timestamp.desc())
                ).all()
                for row in rows:
                    mapped = row_to_dict(row)
                    room = str(mapped.get("room") or "")
                    if room and room not in newest:
                        newest[room] = mapped
        return newest

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        with self._db.session() as session:
            rows = session.scalars(
                select(CallLog)
                .order_by(CallLog.timestamp.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            return [row_to_dict(row) for row in rows]

    async def set_outcome(self, call_id: str, *, outcome: str, reason: str) -> None:
        with self._db.session() as session:
            session.execute(
                update(CallLog)
                .where(CallLog.id == call_id)
                .values(outcome=outcome, reason=reason)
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
            with self._db.session() as session:
                session.execute(
                    update(CallLog)
                    .where(CallLog.id == existing["id"])
                    .values(
                        phone_number=phone_number
                        or existing.get("phone_number")
                        or "",
                        lead_name=lead_name or existing.get("lead_name") or "",
                        outcome=outcome,
                        reason=reason,
                        duration_seconds=duration_seconds,
                        transcript=transcript,
                    )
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
