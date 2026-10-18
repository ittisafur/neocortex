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

from neocortex.db.d1 import D1


class AppointmentsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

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
        await self._db.run(
            """
            INSERT INTO appointments (
                id, name, phone, date, time, service, status, created_at, timezone
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            full_id,
            name,
            phone,
            date,
            time,
            service,
            status,
            now,
            tz,
        )
        created = await self.get(full_id)
        assert created is not None
        return created

    async def get(self, appointment_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM appointments WHERE id = ?", appointment_id
        )

    async def check_slot(self, date: str, time: str) -> bool:
        """True if the (date, time) slot has no booked appointment."""
        row = await self._db.first(
            """
            SELECT id FROM appointments
            WHERE date = ? AND time = ? AND status = 'booked'
            LIMIT 1
            """,
            date,
            time,
        )
        return row is None

    async def list(self, *, page: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        return await self._db.all(
            """
            SELECT * FROM appointments
            ORDER BY created_at DESC LIMIT ? OFFSET ?
            """,
            limit,
            offset,
        )

    async def list_with_call(
        self, *, page: int = 1, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Appointments plus the newest matching booked `call_logs.id`
        for the same phone (mirrors `listAppointmentsWithCall`).
        """
        offset = max(0, (page - 1) * limit)
        rows = await self._db.all(
            """
            SELECT
                appointments.*,
                (
                    SELECT call_logs.id FROM call_logs
                    WHERE call_logs.phone_number = appointments.phone
                      AND call_logs.outcome = 'booked'
                    ORDER BY call_logs.timestamp DESC
                    LIMIT 1
                ) AS call_id
            FROM appointments
            ORDER BY appointments.created_at DESC
            LIMIT ? OFFSET ?
            """,
            limit,
            offset,
        )
        return rows
