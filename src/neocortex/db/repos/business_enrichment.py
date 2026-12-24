"""Repo for the `business_enrichment` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from `EnrichmentService.getEnrichment` / `upsertEnrichmentStatus` in
`scout-legacy/apps/api/src/services/enrichment.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from neocortex.db.models import BusinessEnrichment
from neocortex.db.session import Database, row_to_dict


class BusinessEnrichmentRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(BusinessEnrichment).where(
                    BusinessEnrichment.business_id == business_id
                )
            ).first()
            return row_to_dict(row) if row is not None else None

    async def upsert(self, business_id: str, **fields: Any) -> dict[str, Any]:
        """Partial upsert: only keys present in `fields` overwrite; missing
        keys keep existing values on update, or defaults on insert."""
        now = datetime.now(timezone.utc).isoformat()
        existing = await self.get_by_business_id(business_id)

        enrich_status = fields.get(
            "enrich_status",
            (existing or {}).get("enrich_status", "pending"),
        )
        contacts_found = fields.get(
            "contacts_found", (existing or {}).get("contacts_found", 0)
        )
        summary = fields.get("summary", (existing or {}).get("summary", ""))
        content_hash = fields.get(
            "content_hash", (existing or {}).get("content_hash", "")
        )
        enriched_at = fields.get(
            "enriched_at", (existing or {}).get("enriched_at", "")
        )
        updated_at = fields.get("updated_at", now)

        values = {
            "enrich_status": str(enrich_status or "pending"),
            "contacts_found": int(contacts_found or 0),
            "summary": str(summary or ""),
            "content_hash": str(content_hash or ""),
            "enriched_at": str(enriched_at or ""),
            "updated_at": updated_at,
        }

        if existing:
            with self._db.session() as session:
                session.execute(
                    update(BusinessEnrichment)
                    .where(BusinessEnrichment.business_id == business_id)
                    .values(**values)
                )
        else:
            row_id = "enr_" + uuid.uuid4().hex
            with self._db.session() as session:
                session.add(
                    BusinessEnrichment(
                        id=row_id,
                        business_id=business_id,
                        created_at=now,
                        **values,
                    )
                )

        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
