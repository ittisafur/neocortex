"""Repo for the `opportunities` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the opportunities write/read paths in
`scout-legacy/apps/api/src/services/analysis.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class OpportunitiesRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            "SELECT * FROM opportunities WHERE business_id = ? ORDER BY created_at DESC",
            business_id,
        )

    async def delete_for_business(self, business_id: str) -> None:
        await self._db.run("DELETE FROM opportunities WHERE business_id = ?", business_id)

    async def insert_many(
        self, business_id: str, items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        created: list[dict[str, Any]] = []
        for item in items:
            row_id = "opp_" + uuid.uuid4().hex
            service_category = str(
                item.get("service_category") or item.get("serviceCategory") or ""
            ).upper()
            await self._db.run(
                """
                INSERT INTO opportunities (
                    id, business_id, service_category, title, description,
                    estimated_value_low, estimated_value_high, confidence,
                    evidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row_id,
                business_id,
                service_category,
                str(item.get("title") or ""),
                str(item.get("description") or ""),
                float(item.get("estimated_value_low") or 0),
                float(item.get("estimated_value_high") or 0),
                float(item.get("confidence") or 0),
                str(item.get("evidence") or ""),
                now,
            )
            created.append(
                {
                    "id": row_id,
                    "business_id": business_id,
                    "service_category": service_category,
                    "title": str(item.get("title") or ""),
                    "description": str(item.get("description") or ""),
                    "estimated_value_low": float(item.get("estimated_value_low") or 0),
                    "estimated_value_high": float(item.get("estimated_value_high") or 0),
                    "confidence": float(item.get("confidence") or 0),
                    "evidence": str(item.get("evidence") or ""),
                    "created_at": now,
                }
            )
        return created
