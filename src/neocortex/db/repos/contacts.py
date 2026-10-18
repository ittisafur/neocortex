"""Repo for the `contacts` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from contact insert/list paths in
`scout-legacy/apps/api/src/services/enrichment.ts` and the primary-first
read in `dossier.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class ContactsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            """
            SELECT * FROM contacts
            WHERE business_id = ?
            ORDER BY is_primary DESC, created_at DESC
            """,
            business_id,
        )

    async def delete_for_business(self, business_id: str) -> None:
        await self._db.run("DELETE FROM contacts WHERE business_id = ?", business_id)

    async def insert(
        self,
        business_id: str,
        *,
        full_name: str = "",
        first_name: str = "",
        last_name: str = "",
        title: str = "",
        email: str = "",
        email_status: str = "unknown",
        phone: str = "",
        linkedin_url: str = "",
        source_provider: str = "",
        confidence: float = 0,
        is_primary: bool = False,
        verified_at: str = "",
        enriched_at: str = "",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        row_id = "ct_" + uuid.uuid4().hex
        enriched = enriched_at or now
        await self._db.run(
            """
            INSERT INTO contacts (
                id, business_id, full_name, first_name, last_name, title,
                email, email_status, phone, linkedin_url, source_provider,
                confidence, is_primary, verified_at, enriched_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row_id,
            business_id,
            full_name or "",
            first_name or "",
            last_name or "",
            title or "",
            email or "",
            email_status or "unknown",
            phone or "",
            linkedin_url or "",
            source_provider or "",
            float(confidence or 0),
            1 if is_primary else 0,
            verified_at or "",
            enriched,
            now,
            now,
        )
        row = await self._db.first("SELECT * FROM contacts WHERE id = ?", row_id)
        assert row is not None
        return row
