"""Repo for the `business_sources` table. See `infra/migrations/0003_scout.sql`
for schema.

Ported from `DiscoveryService.attachSource` in
`scout-legacy/apps/api/src/services/discovery.ts`. Writes one
`INSERT … ON CONFLICT (provider, provider_record_id) DO UPDATE` so a
retry keeps the original `id` and `first_seen_at`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from neocortex.db.models import BusinessSource
from neocortex.db.session import Database, row_to_dict


class BusinessSourcesRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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
        source_id = "src_" + uuid.uuid4().hex
        stmt = insert(BusinessSource).values(
            id=source_id,
            business_id=business_id,
            provider=provider,
            provider_record_id=provider_record_id,
            raw_reference=final_raw_reference,
            first_seen_at=now,
            last_seen_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["provider", "provider_record_id"],
            set_={
                "business_id": business_id,
                "last_seen_at": now,
                "raw_reference": final_raw_reference,
            },
        )
        with self._db.session() as session:
            session.execute(stmt)

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(BusinessSource)
                .where(BusinessSource.business_id == business_id)
                .order_by(BusinessSource.first_seen_at.asc())
            ).all()
            return [row_to_dict(row) for row in rows]
