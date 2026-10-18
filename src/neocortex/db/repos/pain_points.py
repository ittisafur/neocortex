"""Repo for the `pain_points` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the pain-points write/read paths in
`scout-legacy/apps/api/src/services/analysis.ts`
(`delete`+`insert` in `runAnalyze`, `getPainPoints`).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class PainPointsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            "SELECT * FROM pain_points WHERE business_id = ? ORDER BY created_at DESC",
            business_id,
        )

    async def delete_for_business(self, business_id: str) -> None:
        await self._db.run("DELETE FROM pain_points WHERE business_id = ?", business_id)

    async def insert_many(
        self,
        business_id: str,
        items: list[dict[str, Any]],
        *,
        source: str = "ai",
    ) -> list[dict[str, Any]]:
        """Replace is caller's job (`delete_for_business` first). Inserts one
        row per item; every column is never-None (`""` / `0`)."""
        now = datetime.now(timezone.utc).isoformat()
        created: list[dict[str, Any]] = []
        for item in items:
            row_id = "pain_" + uuid.uuid4().hex
            await self._db.run(
                """
                INSERT INTO pain_points (
                    id, business_id, category, title, description, evidence,
                    confidence, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row_id,
                business_id,
                str(item.get("category") or ""),
                str(item.get("title") or ""),
                str(item.get("description") or ""),
                str(item.get("evidence") or ""),
                float(item.get("confidence") or 0),
                source,
                now,
            )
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
        return created
