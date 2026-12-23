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

from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT, is_demo, utc_day_start_iso
from neocortex.db.d1 import D1
from neocortex.db.repos.jobs import active_job_cutoff
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD


def _safe_json_loads(raw: Any, default: Any) -> Any:
    """Parse a JSON string column back into a Python object, falling back
    to `default` on anything falsy or unparseable — mirrors `mapCampaign`'s
    `try { JSON.parse(...) } catch { null }` for `atlasIcpJson`, extended
    to `geography`/`filters` too (those are never actually malformed in
    practice since this repo is the only writer, but defensive parsing
    costs nothing and matches this codebase's general style elsewhere,
    e.g. `neocortex.knowledge.ingestion`'s own defensive error handling)."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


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
    mapped["geography"] = _safe_json_loads(mapped.pop("geography_json", "{}"), {})
    mapped["filters"] = _safe_json_loads(mapped.pop("filters_json", "{}"), {})
    mapped["atlas_icp_json"] = _safe_json_loads(mapped.get("atlas_icp_json", ""), {})
    mapped["autopilot_enabled"] = bool(mapped.get("autopilot_enabled", 0))
    return mapped


class CampaignsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list(
        self,
        *,
        limit: int | None = None,
        created_by_user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Campaigns newest-first. When `created_by_user_id` is set, only
        that owner's rows (desk ACL). Omit for unrestricted viewers."""
        clauses: list[str] = []
        params: list[Any] = []
        if created_by_user_id is not None:
            clauses.append("created_by_user_id = ?")
            params.append(created_by_user_id)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        sql = f"SELECT * FROM campaigns {where}ORDER BY created_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = await self._db.all(sql, *params)
        return [_map_row(row) for row in rows]

    async def list_autopilot_campaigns(self) -> list[dict[str, Any]]:
        """Port of `CampaignService.listAutopilotCampaigns` — campaigns with
        `autopilot_enabled=1` in `active` or `draft` status (lowercase DB
        values; no `workspace_id` filter)."""
        rows = await self._db.all(
            """
            SELECT * FROM campaigns
            WHERE autopilot_enabled = 1
              AND status IN ('active', 'draft')
            ORDER BY created_at DESC
            """
        )
        return [_map_row(row) for row in rows]

    async def get(self, campaign_id: str) -> dict[str, Any] | None:
        row = await self._db.first("SELECT * FROM campaigns WHERE id = ?", campaign_id)
        return _map_row(row) if row else None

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
        row = await self._db.first(
            """
            SELECT COUNT(*) AS c FROM campaigns
            WHERE created_by_user_id = ? AND created_at >= ?
            """,
            user_id,
            since_iso,
        )
        return int(row["c"]) if row else 0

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
        await self._db.run(
            """
            INSERT INTO campaigns (
                id, name, description, industry, geography_json, filters_json,
                status, atlas_icp_id, atlas_icp_json, atlas_profile_id,
                autopilot_enabled, autopilot_target_leads, autopilot_min_score,
                created_by_user_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            campaign_id,
            name,
            description,
            industry,
            json.dumps(geography),
            json.dumps(filters),
            atlas_icp_id,
            atlas_icp_json,
            atlas_profile_id,
            1 if autopilot_enabled else 0,
            autopilot_target_leads,
            autopilot_min_score,
            created_by_user_id,
            now,
            now,
        )
        created = await self.get(campaign_id)
        assert created is not None  # just inserted; must exist
        return created

    async def update_status(self, campaign_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE campaigns SET status = ?, updated_at = ? WHERE id = ?",
            status,
            now,
            campaign_id,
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
        discovered_row = await self._db.first(
            "SELECT COUNT(*) AS c FROM campaign_leads WHERE campaign_id = ?",
            campaign_id,
        )
        businesses_discovered = int(discovered_row["c"]) if discovered_row else 0

        websites_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN businesses b ON b.id = cl.business_id
            WHERE cl.campaign_id = ? AND b.website_url != ''
            """,
            campaign_id,
        )
        websites_found = int(websites_row["c"]) if websites_row else 0

        researched_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN business_research br ON br.business_id = cl.business_id
            WHERE cl.campaign_id = ? AND br.research_status = 'completed'
            """,
            campaign_id,
        )
        researched = int(researched_row["c"]) if researched_row else 0

        analyzed_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN lead_scores ls ON ls.business_id = cl.business_id
            WHERE cl.campaign_id = ?
            """,
            campaign_id,
        )
        analyzed = int(analyzed_row["c"]) if analyzed_row else 0

        contacts_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN contacts c ON c.business_id = cl.business_id
            WHERE cl.campaign_id = ?
            """,
            campaign_id,
        )
        contacts_found = int(contacts_row["c"]) if contacts_row else 0

        jobs_pending_row = await self._db.first(
            """
            SELECT COUNT(*) AS c FROM jobs
            WHERE entity_type = 'campaign' AND entity_id = ?
              AND status IN ('queued', 'running') AND created_at >= ?
            """,
            campaign_id,
            active_job_cutoff(),
        )
        jobs_pending = int(jobs_pending_row["c"]) if jobs_pending_row else 0

        jobs_failed_row = await self._db.first(
            """
            SELECT COUNT(*) AS c FROM jobs
            WHERE entity_type = 'campaign' AND entity_id = ? AND status = 'failed'
            """,
            campaign_id,
        )
        jobs_failed = int(jobs_failed_row["c"]) if jobs_failed_row else 0

        qualified_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN lead_scores ls ON ls.business_id = cl.business_id
            LEFT JOIN business_research r ON r.business_id = cl.business_id
            WHERE cl.campaign_id = ? AND ls.overall_score >= ?
              -- a score from before the site became unreadable is not current
              AND COALESCE(r.research_status, '') <> 'failed'
            """,
            campaign_id,
            QUALIFY_THRESHOLD,
        )
        qualified_leads = int(qualified_row["c"]) if qualified_row else 0

        needs_review_row = await self._db.first(
            """
            SELECT COUNT(*) AS c
            FROM campaign_leads cl
            JOIN business_research r ON r.business_id = cl.business_id
            WHERE cl.campaign_id = ? AND r.research_status = 'failed'
            """,
            campaign_id,
        )
        needs_review = int(needs_review_row["c"]) if needs_review_row else 0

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
