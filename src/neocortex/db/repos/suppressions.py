"""Repo for the `suppressions` table (do-not-contact list).
See `infra/migrations/0016_call_compliance.sql`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1

KINDS = frozenset({"phone", "email", "domain"})


class SuppressionsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def add(
        self, kind: str, value: str, *, reason: str = "", source: str = ""
    ) -> dict[str, Any]:
        """Idempotently suppress a phone (E.164), email or domain."""
        if kind not in KINDS:
            raise ValueError(f"unknown suppression kind: {kind}")
        value = value.strip().lower() if kind != "phone" else value.strip()
        if not value:
            raise ValueError("suppression value is required")
        await self._db.run(
            """
            INSERT OR IGNORE INTO suppressions (id, kind, value, reason, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            "sup_" + uuid.uuid4().hex,
            kind,
            value,
            reason,
            source,
            datetime.now(timezone.utc).isoformat(),
        )
        row = await self._db.first(
            "SELECT * FROM suppressions WHERE kind = ? AND value = ?", kind, value
        )
        assert row is not None
        return row

    async def is_suppressed(self, kind: str, value: str) -> bool:
        value = value.strip().lower() if kind != "phone" else value.strip()
        if not value:
            return False
        row = await self._db.first(
            "SELECT 1 AS hit FROM suppressions WHERE kind = ? AND value = ?",
            kind,
            value,
        )
        return row is not None
