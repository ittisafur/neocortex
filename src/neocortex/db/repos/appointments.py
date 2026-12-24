"""Repo for the `appointments` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertAppointment`/`checkSlot`/
`listAppointments`/`listAppointmentsWithCall`). `nextAvailable` stays in
the HTTP/time layer (needs zone helpers) — this repo only owns the D1
slot-check and CRUD the agent hits via `/internal/appointments*`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import select

from neocortex.db.models import Appointment, CallLog
from neocortex.db.session import Database, row_to_dict


class AppointmentsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def create(
        self,
        *,
        name: str,
        phone: str,
        date: str,
        time: str,
        service: str,
        tz: str = "",
        status: str = "booked",
    ) -> dict[str, Any]:
        """Insert a booking. Returns the full row; callers that need the
        short booking id use `created["id"][:8].upper()` (same as
        sales-agent's `insertAppointment` return shape).

        `tz` maps to the D1 `timezone` column (named `tz` here to avoid
        clashing with `datetime.timezone`).
        """
        full_id = str(uuid.uuid4())
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                Appointment(
                    id=full_id,
                    name=name,
                    phone=phone,
                    date=date,
                    time=time,
                    service=service,
                    status=status,
                    created_at=now,
                    timezone=tz,
                )
            )
        created = await self.get(full_id)
        assert created is not None
        return created

    async def get(self, appointment_id: str) -> dict[str, Any] | None:
        if not isinstance(appointment_id, str):
            return None
        with self._db.session() as session:
            row = session.scalars(
                select(Appointment).where(Appointment.id == appointment_id)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def check_slot(self, date: str, time: str) -> bool:
        """True if the (date, time) slot has no booked appointment."""
        with self._db.session() as session:
            row = session.scalars(
                select(Appointment.id)
                .where(
                    Appointment.date == date,
                    Appointment.time == time,
                    Appointment.status == "booked",
                )
                .limit(1)
            ).first()
            return row is None

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        with self._db.session() as session:
            rows = session.scalars(
                select(Appointment)
                .order_by(Appointment.created_at.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            return [row_to_dict(row) for row in rows]

    async def list_with_call(
        self, *, page: int = 1, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Appointments plus the newest matching booked `call_logs.id`
        for the same phone (mirrors `listAppointmentsWithCall`).
        """
        offset = max(0, (page - 1) * limit)
        call_id = (
            select(CallLog.id)
            .where(
                CallLog.phone_number == Appointment.phone,
                CallLog.outcome == "booked",
            )
            .order_by(CallLog.timestamp.desc())
            .limit(1)
            .correlate(Appointment)
            .scalar_subquery()
        )
        with self._db.session() as session:
            rows = session.execute(
                select(Appointment, call_id.label("call_id"))
                .order_by(Appointment.created_at.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            out: list[dict[str, Any]] = []
            for appointment, matched_call_id in rows:
                item = row_to_dict(appointment)
                item["call_id"] = matched_call_id
                out.append(item)
            return out
