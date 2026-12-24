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

from sqlalchemy import select

from neocortex.db.models import Business, CampaignLead, LeadScore
from neocortex.db.session import Database, row_to_dict


class CampaignLeadsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def attach(
        self, *, campaign_id: str, business_id: str, status: str = "discovered"
    ) -> None:
        """Port of `attachToCampaign`: no-op if `(campaign_id, business_id)`
        is already linked, otherwise insert a new `campaign_leads` row."""
        with self._db.session() as session:
            existing = session.scalars(
                select(CampaignLead.id).where(
                    CampaignLead.campaign_id == campaign_id,
                    CampaignLead.business_id == business_id,
                )
            ).first()
            if existing:
                return
            session.add(
                CampaignLead(
                    id="cl_" + uuid.uuid4().hex,
                    campaign_id=campaign_id,
                    business_id=business_id,
                    status=status,
                    added_at=datetime.now(timezone.utc).isoformat(),
                )
            )

    async def list_for_campaign(self, campaign_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(CampaignLead)
                .where(CampaignLead.campaign_id == campaign_id)
                .order_by(CampaignLead.added_at.desc())
            ).all()
            return [row_to_dict(row) for row in rows]

    async def list_unscored_with_website(self, campaign_id: str) -> list[str]:
        with self._db.session() as session:
            rows = session.scalars(
                select(Business.id)
                .join(CampaignLead, CampaignLead.business_id == Business.id)
                .outerjoin(LeadScore, LeadScore.business_id == Business.id)
                .where(
                    CampaignLead.campaign_id == campaign_id,
                    Business.website_url != "",
                    LeadScore.id.is_(None),
                )
                .order_by(CampaignLead.added_at)
            ).all()
            return list(rows)
