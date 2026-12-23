"""Repo for the `campaign_leads` table. See `infra/migrations/0003_scout.sql`
for schema.

Ported from `DiscoveryService.attachToCampaign` in
`scout-legacy/apps/api/src/services/discovery.ts`: an existing-check
against the `(campaign_id, business_id)` unique index
(`campaign_leads_campaign_business_uidx` in the migration) followed by a
no-op if already attached, otherwise an insert — same find-then-branch
style as `business_sources.py::upsert`, for the same reason (no `ON
CONFLICT` precedent in this repo yet).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class CampaignLeadsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def attach(
        self, *, campaign_id: str, business_id: str, status: str = "discovered"
    ) -> None:
        """Port of `attachToCampaign`: no-op if `(campaign_id, business_id)`
        is already linked, otherwise insert a new `campaign_leads` row."""
        existing = await self._db.first(
            "SELECT id FROM campaign_leads WHERE campaign_id = ? AND business_id = ?",
            campaign_id,
            business_id,
        )
        if existing:
            return

        lead_id = "cl_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO campaign_leads (id, campaign_id, business_id, status, added_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            lead_id,
            campaign_id,
            business_id,
            status,
            now,
        )

    async def list_for_campaign(self, campaign_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            "SELECT * FROM campaign_leads WHERE campaign_id = ? ORDER BY added_at DESC",
            campaign_id,
        )

    async def list_unscored_with_website(self, campaign_id: str) -> list[str]:
        rows = await self._db.all(
            """
            SELECT b.id FROM campaign_leads cl
            JOIN businesses b ON b.id = cl.business_id
            LEFT JOIN lead_scores ls ON ls.business_id = b.id
            WHERE cl.campaign_id = ? AND b.website_url != '' AND ls.id IS NULL
            ORDER BY cl.added_at
            """,
            campaign_id,
        )
        return [row["id"] for row in rows]
