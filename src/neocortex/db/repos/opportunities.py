"""Repo for the `opportunities` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the opportunities write/read paths in
`scout-legacy/apps/api/src/services/analysis.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, insert, select

from neocortex.db.models import Opportunity
from neocortex.db.repos.pain_points import chunk_rows
from neocortex.db.session import Database, row_to_dict

# 10 bound columns per row; stay under D1's 100-parameter cap.
_INSERT_CHUNK = 9


class OpportunitiesRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(Opportunity)
                .where(Opportunity.business_id == business_id)
                .order_by(Opportunity.created_at.desc())
            ).all()
            return [row_to_dict(row) for row in rows]

    async def delete_for_business(self, business_id: str) -> None:
        with self._db.session() as session:
            session.execute(
                delete(Opportunity).where(Opportunity.business_id == business_id)
            )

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
        for chunk in chunk_rows(created, _INSERT_CHUNK):
            with self._db.session() as session:
                session.execute(insert(Opportunity).values(chunk))
        return created
