"""Repo for the `business_sources` table. See `infra/migrations/0003_scout.sql`
for schema.

Ported from `DiscoveryService.attachSource` in
`scout-legacy/apps/api/src/services/discovery.ts`: find-then-update-or-
insert against the `(provider, provider_record_id)` unique index
(`business_sources_provider_record_uidx` in the migration) rather than a
real upsert statement — mirrors the TS's explicit select-then-branch
instead of a `ON CONFLICT` clause (D1/SQLite supports `ON CONFLICT`, but
there's no in-repo precedent for it yet, and the TS didn't use it either,
so this stays a direct, obvious port).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class BusinessSourcesRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def upsert(
        self,
        *,
        business_id: str,
        provider: str,
        provider_record_id: str,
        raw_reference: str = "",
    ) -> None:
        """Port of `attachSource`: if a row already exists for
        `(provider, provider_record_id)`, re-point it at `business_id` and
        bump `last_seen_at`/`raw_reference`; otherwise insert a new row.
        `raw_reference` defaults to `provider_record_id` when not given,
        same as the TS's `item.rawReference ?? item.providerRecordId`.
        """
        now = datetime.now(timezone.utc).isoformat()
        final_raw_reference = raw_reference or provider_record_id

        existing = await self._db.first(
            "SELECT id FROM business_sources WHERE provider = ? AND provider_record_id = ?",
            provider,
            provider_record_id,
        )
        if existing:
            await self._db.run(
                "UPDATE business_sources SET business_id = ?, last_seen_at = ?, "
                "raw_reference = ? WHERE id = ?",
                business_id,
                now,
                final_raw_reference,
                existing["id"],
            )
            return

        source_id = "src_" + uuid.uuid4().hex
        await self._db.run(
            """
            INSERT INTO business_sources (
                id, business_id, provider, provider_record_id, raw_reference,
                first_seen_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            source_id,
            business_id,
            provider,
            provider_record_id,
            final_raw_reference,
            now,
            now,
        )

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            "SELECT * FROM business_sources WHERE business_id = ? ORDER BY first_seen_at ASC",
            business_id,
        )
