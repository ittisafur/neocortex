"""Repo for the `campaigns` table. See `infra/migrations/0003_scout.sql` for
schema.

Ported from `scout-legacy/apps/api/src/services/campaigns.ts`
(`mapCampaign`/`CampaignService.list`/`.get`/`.create`/`.getStats`),
adapted to this schema's "never NULL" convention and dropped
`workspace_id` entirely (see the migration's header comment — Scout was
already single-tenant). `createFromAtlas`/`listAutopilotCampaigns` are not
ported here: no caller exists yet for Atlas-driven campaign creation in
this phase (Atlas ICP import is a later phase), so this repo only exposes
the plain-create path `discovery.py`/`routes.py` actually need.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update

from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT, is_demo, utc_day_start_iso
from neocortex.db.models import (
    Business,
    BusinessResearch,
    Campaign,
    CampaignLead,
    Contact,
    Job,
    LeadScore,
)
from neocortex.db.repos.jobs import active_job_cutoff
from neocortex.db.session import Database, row_to_dict
from neocortex.scout.lifecycle import QUALIFIED_STAGES
from neocortex.scout.schemas import load_campaign_json


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw `campaigns` row into the public dict shape:
    `geography_json`/`filters_json` are parsed into `geography`/`filters`
    keys (dropping the `_json` suffix, same rename convention as
    `neocortex.db.repos.profiles._map_row`'s `_JSON_FIELDS`); `atlas_icp_json`
    is parsed in place (same key name — unlike `geography`/`filters`, the
    TS source already calls this field `atlasIcpJson` itself, so there's no
    rename to port). `autopilot_enabled` is coerced to a real Python bool
    (D1 stores it as 0/1)."""
    mapped = dict(row)
    mapped["geography"] = load_campaign_json(mapped.pop("geography_json", "{}"), {})
    filters = load_campaign_json(mapped.pop("filters_json", "{}"), {})
    if not isinstance(filters, dict):
        filters = {}
    stored = filters.get("industries")
    niches: list[str] = []
    if isinstance(stored, list):
        niches = [item for item in stored if isinstance(item, str) and item]
    industry = mapped.get("industry") or ""
    if len(niches) < 2:
        niches = [industry] if industry else []
    mapped["filters"] = {key: value for key, value in filters.items() if key != "industries"}
    mapped["industries"] = niches
    mapped["industry"] = ", ".join(niches) if niches else ""
    mapped["atlas_icp_json"] = load_campaign_json(mapped.get("atlas_icp_json", ""), {})
    mapped["autopilot_enabled"] = bool(mapped.get("autopilot_enabled", 0))
    return mapped


def _campaign_dict(row: Campaign) -> dict[str, Any]:
    return _map_row(row_to_dict(row))


class CampaignsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list(
        self,
        *,
        limit: int | None = None,
        created_by_user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Campaigns newest-first. When `created_by_user_id` is set, only
        that owner's rows (desk ACL). Omit for unrestricted viewers."""
        stmt = select(Campaign).order_by(Campaign.created_at.desc())
        if created_by_user_id is not None:
            stmt = stmt.where(Campaign.created_by_user_id == created_by_user_id)
        if limit is not None:
            stmt = stmt.limit(limit)
        with self._db.session() as session:
            rows = session.scalars(stmt).all()
            return [_campaign_dict(row) for row in rows]

    async def list_autopilot_campaigns(self) -> list[dict[str, Any]]:
        """Port of `CampaignService.listAutopilotCampaigns` — campaigns with
        `autopilot_enabled=1` in `active` or `draft` status (lowercase DB
        values; no `workspace_id` filter)."""
        with self._db.session() as session:
            rows = session.scalars(
                select(Campaign)
                .where(
                    Campaign.autopilot_enabled == 1,
                    Campaign.status.in_(("active", "draft")),
                )
                .order_by(Campaign.created_at.desc())
            ).all()
            return [_campaign_dict(row) for row in rows]

    async def get(self, campaign_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(Campaign).where(Campaign.id == campaign_id)
            ).first()
            return _campaign_dict(row) if row is not None else None

    async def accessible(
        self,
        campaign_id: str,
        *,
        user_id: str | None,
        unrestricted: bool,
    ) -> dict[str, Any] | None:
        """Return the campaign if it exists and the viewer may see it."""
        campaign = await self.get(campaign_id)
        if campaign is None:
            return None
        owned = bool(user_id) and campaign.get("created_by_user_id") == user_id
        return campaign if unrestricted or owned else None

    async def count_created_since(self, user_id: str, since_iso: str) -> int:
        with self._db.session() as session:
            n = session.scalar(
                select(func.count())
                .select_from(Campaign)
                .where(
                    Campaign.created_by_user_id == user_id,
                    Campaign.created_at >= since_iso,
                )
            )
            return int(n or 0)

    async def demo_daily_limit_reached(self, user: dict[str, Any] | None) -> bool:
        """True when `user` is a demo account at/over the daily campaign create cap."""
        if not user or not is_demo(user.get("role")):
            return False
        count = await self.count_created_since(user["id"], utc_day_start_iso())
        return count >= DEMO_CAMPAIGN_DAILY_LIMIT

    async def create(
        self,
        *,
        name: str,
        description: str = "",
        industry: str,
        geography: dict,
        filters: dict,
        atlas_icp_id: str = "",
        atlas_icp_json: str = "",
        atlas_profile_id: str = "",
        autopilot_enabled: bool = False,
        autopilot_target_leads: int = 40,
        autopilot_min_score: float = 0.55,
        created_by_user_id: str = "",
    ) -> dict[str, Any]:
        """Insert a new campaign row: status='draft'. Returns the created
        row via `get()`.

        `geography`/`filters` are plain dicts, JSON-encoded here;
        `atlas_icp_json` is accepted as an already-serialized string (not a
        dict) since nothing in this phase actually populates it yet — a
        later Atlas-ICP-import phase is expected to pass a real JSON string
        through unchanged, same as `atlas_icp_id`/`atlas_profile_id`.
        """
        campaign_id = "camp_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                Campaign(
                    id=campaign_id,
                    name=name,
                    description=description,
                    industry=industry,
                    geography_json=json.dumps(geography),
                    filters_json=json.dumps(filters),
                    status="draft",
                    atlas_icp_id=atlas_icp_id,
                    atlas_icp_json=atlas_icp_json,
                    atlas_profile_id=atlas_profile_id,
                    autopilot_enabled=1 if autopilot_enabled else 0,
                    autopilot_target_leads=autopilot_target_leads,
                    autopilot_min_score=autopilot_min_score,
                    icp_id="",
                    created_by_user_id=created_by_user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        created = await self.get(campaign_id)
        assert created is not None  # just inserted; must exist
        return created

    async def update_status(self, campaign_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(Campaign)
                .where(Campaign.id == campaign_id)
                .values(status=status, updated_at=now)
            )

    async def get_stats(self, campaign_id: str) -> dict[str, Any]:
        """Port of `CampaignService.getStats`. `analyzed`/`contacts_found`
        are real JOINs against Phase 2b tables; `disqualified_leads` /
        `outreach_drafts` stay 0 (TS also hardcodes those two).

        `jobs_pending`/`jobs_failed` query the EXISTING generic `jobs`
        table directly (`entity_type='campaign'`, `entity_id=campaign_id`)
        rather than a Scout-specific jobs table — see the migration's
        header comment and `neocortex.db.repos.jobs.JobsRepo`.
        """
        with self._db.session() as session:
            businesses_discovered = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .where(CampaignLead.campaign_id == campaign_id)
                )
                or 0
            )
            websites_found = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(Business, Business.id == CampaignLead.business_id)
                    .where(
                        CampaignLead.campaign_id == campaign_id,
                        Business.website_url != "",
                    )
                )
                or 0
            )
            researched = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(
                        BusinessResearch,
                        BusinessResearch.business_id == CampaignLead.business_id,
                    )
                    .where(
                        CampaignLead.campaign_id == campaign_id,
                        BusinessResearch.research_status == "completed",
                    )
                )
                or 0
            )
            analyzed = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(LeadScore, LeadScore.business_id == CampaignLead.business_id)
                    .where(CampaignLead.campaign_id == campaign_id)
                )
                or 0
            )
            contacts_found = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(Contact, Contact.business_id == CampaignLead.business_id)
                    .where(CampaignLead.campaign_id == campaign_id)
                )
                or 0
            )
            jobs_pending = int(
                session.scalar(
                    select(func.count())
                    .select_from(Job)
                    .where(
                        Job.entity_type == "campaign",
                        Job.entity_id == campaign_id,
                        Job.status.in_(("queued", "running")),
                        Job.created_at >= active_job_cutoff(),
                    )
                )
                or 0
            )
            jobs_failed = int(
                session.scalar(
                    select(func.count())
                    .select_from(Job)
                    .where(
                        Job.entity_type == "campaign",
                        Job.entity_id == campaign_id,
                        Job.status == "failed",
                    )
                )
                or 0
            )
            qualified_leads = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(Business, Business.id == CampaignLead.business_id)
                    .where(
                        CampaignLead.campaign_id == campaign_id,
                        Business.lifecycle_status.in_(QUALIFIED_STAGES),
                    )
                )
                or 0
            )
            needs_review = int(
                session.scalar(
                    select(func.count())
                    .select_from(CampaignLead)
                    .join(
                        BusinessResearch,
                        BusinessResearch.business_id == CampaignLead.business_id,
                    )
                    .where(
                        CampaignLead.campaign_id == campaign_id,
                        BusinessResearch.research_status == "failed",
                    )
                )
                or 0
            )

        return {
            "businesses_discovered": businesses_discovered,
            "websites_found": websites_found,
            "researched": researched,
            "analyzed": analyzed,
            "qualified_leads": qualified_leads,
            "disqualified_leads": 0,  # TS hardcodes 0; no separate disqualified status
            "contacts_found": contacts_found,
            "outreach_drafts": 0,  # Phase 3: outreach handoffs / drafts
            "jobs_pending": jobs_pending,
            "jobs_failed": jobs_failed,
            "needs_review": needs_review,
        }
