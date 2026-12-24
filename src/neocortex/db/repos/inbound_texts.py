"""Repo for the `inbound_texts` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertInboundText`/
`listInboundTexts`) — 120s dedupe window on (from, to, body).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from neocortex.db.models import InboundText
from neocortex.db.session import Database, row_to_dict


class InboundTextsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        with self._db.session() as session:
            existing = session.scalars(
                select(InboundText.id)
                .where(
                    InboundText.from_number == from_number,
                    InboundText.to_number == to_number,
                    InboundText.body == body,
                    InboundText.received_at > cutoff,
                )
                .limit(1)
            ).first()
            if existing:
                return {"inserted": False, "id": existing}

            text_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc).isoformat()
            session.add(
                InboundText(
                    id=text_id,
                    from_number=from_number,
                    to_number=to_number,
                    body=body,
                    received_at=now,
                    provider=provider,
                )
            )
        return {"inserted": True, "id": text_id}

    async def get(self, text_id: str) -> dict[str, Any] | None:
        if not isinstance(text_id, str):
            return None
        with self._db.session() as session:
            row = session.scalars(
                select(InboundText).where(InboundText.id == text_id)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def list(
        self, *, phone: str = "", page: int = 1, limit: int = 20
    ) -> list[dict[str, Any]]:
        offset = max(0, (page - 1) * limit)
        with self._db.session() as session:
            stmt = select(InboundText).order_by(InboundText.received_at.desc())
            if phone:
                stmt = stmt.where(InboundText.from_number == phone)
            rows = session.scalars(stmt.limit(limit).offset(offset)).all()
            return [row_to_dict(row) for row in rows]
