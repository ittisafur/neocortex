"""Repo for the `pain_points` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the pain-points write/read paths in
`scout-legacy/apps/api/src/services/analysis.ts`
(`delete`+`insert` in `runAnalyze`, `getPainPoints`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, insert, select

from neocortex.db.models import PainPoint
from neocortex.db.session import Database, row_to_dict

# 9 bound columns per row; stay under D1's 100-parameter cap.
_INSERT_CHUNK = 10


def chunk_rows(items: list[Any], size: int) -> list[list[Any]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


class PainPointsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(PainPoint)
                .where(PainPoint.business_id == business_id)
                .order_by(PainPoint.created_at.desc())
            ).all()
            return [row_to_dict(row) for row in rows]

    async def delete_for_business(self, business_id: str) -> None:
        with self._db.session() as session:
            session.execute(
                delete(PainPoint).where(PainPoint.business_id == business_id)
            )

    async def insert_many(
        self,
        business_id: str,
        items: list[dict[str, Any]],
        *,
        source: str = "ai",
    ) -> list[dict[str, Any]]:
        """Replace is caller's job (`delete_for_business` first). Inserts
        rows in chunks under D1's bound-parameter cap; every column is
        never-None (`""` / `0`)."""
        now = datetime.now(timezone.utc).isoformat()
        created: list[dict[str, Any]] = []
        for item in items:
            row_id = "pain_" + uuid.uuid4().hex
            created.append(
                {
                    "id": row_id,
                    "business_id": business_id,
                    "category": str(item.get("category") or ""),
                    "title": str(item.get("title") or ""),
                    "description": str(item.get("description") or ""),
                    "evidence": str(item.get("evidence") or ""),
                    "confidence": float(item.get("confidence") or 0),
                    "source": source,
                    "created_at": now,
                }
            )
        for chunk in chunk_rows(created, _INSERT_CHUNK):
            with self._db.session() as session:
                session.execute(insert(PainPoint).values(chunk))
        return created
