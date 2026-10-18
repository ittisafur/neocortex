"""Repo for the `business_enrichment` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from `EnrichmentService.getEnrichment` / `upsertEnrichmentStatus` in
`scout-legacy/apps/api/src/services/enrichment.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class BusinessEnrichmentRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM business_enrichment WHERE business_id = ?", business_id
        )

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

        if existing:
            await self._db.run(
                """
                UPDATE business_enrichment SET
                    enrich_status = ?, contacts_found = ?, summary = ?,
                    content_hash = ?, enriched_at = ?, updated_at = ?
                WHERE business_id = ?
                """,
                str(enrich_status or "pending"),
                int(contacts_found or 0),
                str(summary or ""),
                str(content_hash or ""),
                str(enriched_at or ""),
                updated_at,
                business_id,
            )
        else:
            row_id = "enr_" + uuid.uuid4().hex
            await self._db.run(
                """
                INSERT INTO business_enrichment (
                    id, business_id, enrich_status, contacts_found, summary,
                    content_hash, enriched_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row_id,
                business_id,
                str(enrich_status or "pending"),
                int(contacts_found or 0),
                str(summary or ""),
                str(content_hash or ""),
                str(enriched_at or ""),
                now,
                updated_at,
            )

        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
