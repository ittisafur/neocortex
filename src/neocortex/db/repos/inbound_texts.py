"""Repo for the `inbound_texts` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertInboundText`/
`listInboundTexts`) — 120s dedupe window on (from, to, body).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from neocortex.db.d1 import D1


class InboundTextsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        from_number: str,
        to_number: str,
        body: str,
        provider: str = "zadarma",
    ) -> dict[str, Any]:
        """Insert unless an identical (from, to, body) arrived within 120s.
        Returns `{"inserted": bool, "id": str}` matching sales-agent.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
        existing = await self._db.first(
            """
            SELECT id FROM inbound_texts
            WHERE from_number = ? AND to_number = ? AND body = ?
              AND received_at > ?
            LIMIT 1
            """,
            from_number,
            to_number,
            body,
            cutoff,
        )
        if existing:
            return {"inserted": False, "id": existing["id"]}

        text_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO inbound_texts (
                id, from_number, to_number, body, received_at, provider
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            text_id,
            from_number,
            to_number,
            body,
            now,
            provider,
        )
        return {"inserted": True, "id": text_id}

    async def get(self, text_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM inbound_texts WHERE id = ?", text_id
        )

    async def list(
        self, *, phone: str = "", page: int = 1, limit: int = 20
    ) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        if phone:
            return await self._db.all(
                """
                SELECT * FROM inbound_texts
                WHERE from_number = ?
                ORDER BY received_at DESC
                LIMIT ? OFFSET ?
                """,
                phone,
                limit,
                offset,
            )
        return await self._db.all(
            """
            SELECT * FROM inbound_texts
            ORDER BY received_at DESC
            LIMIT ? OFFSET ?
            """,
            limit,
            offset,
        )
