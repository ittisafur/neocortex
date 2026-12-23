"""Scout insights aggregations — port of lead-gen `InsightsService`.

Source: `apps/api/src/services/insights.ts`. Deliberate adaptations for
neocortex:
  - No `workspace_id` filters (single-tenant).
  - Lifecycle statuses are lowercase snake_case in D1
    (`discovered`, `qualified`, `meeting_booked`, …) — TS compared
    UPPER_SNAKE literals; SQL here uses the lowercase forms.
  - `outreach_handoffs` does not exist yet (Phase 3) — handoff-derived
    fields return empty / zero with a one-line Phase 3 comment.
  - Never-NULL TEXT columns use `NULLIF(..., '')` before `COALESCE` so
    blank values still surface as `'unknown'`.
  - Optional `owner_user_id` scopes aggregates to businesses under that
    user's campaigns (desk ACL); omit for superadmin/machine.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1

# Lifecycle buckets used by segment / cost aggregations (lowercase DB values).
_ENGAGED = ("replied", "meeting_booked", "won")
_BOOKED = ("meeting_booked", "won")
_QUALIFIED_PLUS = (
    "qualified",
    "contact_found",
    "outreach_ready",
    "contacted",
    "replied",
    "meeting_booked",
    "won",
)

_OWNER_BIZ = (
    "EXISTS ("
    "SELECT 1 FROM campaign_leads cl "
    "JOIN campaigns c ON c.id = cl.campaign_id "
    "WHERE cl.business_id = b.id AND c.created_by_user_id = ?"
    ")"
)


class InsightsService:
    def __init__(self, env: Any) -> None:
        self._db = D1(env.DB)

    def _owner_clause(self, owner_user_id: str | None) -> tuple[str, list[Any]]:
        if not owner_user_id:
            return "1 = 1", []
        return _OWNER_BIZ, [owner_user_id]

    async def funnel(
        self,
        campaign_id: str | None = None,
        *,
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        owner_sql, owner_params = self._owner_clause(owner_user_id)
        if campaign_id:
            stages = await self._db.all(
                f"""
                SELECT b.lifecycle_status AS stage, COUNT(*) AS count
                FROM businesses b
                JOIN campaign_leads cl ON cl.business_id = b.id
                WHERE cl.campaign_id = ? AND {owner_sql}
                GROUP BY b.lifecycle_status
                ORDER BY count DESC
                """,
                campaign_id,
                *owner_params,
            )
        else:
            stages = await self._db.all(
                f"""
                SELECT b.lifecycle_status AS stage, COUNT(*) AS count
                FROM businesses b
                WHERE {owner_sql}
                GROUP BY b.lifecycle_status
                ORDER BY count DESC
                """,
                *owner_params,
            )

        # Phase 3: outreach_handoffs table does not exist yet.
        handoffs: list[dict[str, Any]] = []

        return {
            "lifecycle": stages,
            "handoffs": handoffs,
            "campaignId": campaign_id or None,
        }

    async def segments(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        engaged_in = ", ".join(f"'{s}'" for s in _ENGAGED)
        booked_in = ", ".join(f"'{s}'" for s in _BOOKED)
        owner_sql, owner_params = self._owner_clause(owner_user_id)

        by_industry = await self._db.all(
            f"""
            SELECT COALESCE(NULLIF(b.industry, ''), 'unknown') AS industry,
                   COUNT(*) AS leads,
                   SUM(CASE WHEN b.lifecycle_status IN ({engaged_in}) THEN 1 ELSE 0 END) AS engaged,
                   SUM(CASE WHEN b.lifecycle_status IN ({booked_in}) THEN 1 ELSE 0 END) AS booked
            FROM businesses b
            WHERE {owner_sql}
            GROUP BY industry
            ORDER BY leads DESC
            LIMIT 30
            """,
            *owner_params,
        )

        by_geo = await self._db.all(
            f"""
            SELECT COALESCE(NULLIF(b.state, ''), 'unknown') AS state,
                   COALESCE(NULLIF(b.city, ''), 'unknown') AS city,
                   COUNT(*) AS leads,
                   SUM(CASE WHEN b.lifecycle_status IN ({booked_in}) THEN 1 ELSE 0 END) AS booked
            FROM businesses b
            WHERE {owner_sql}
            GROUP BY state, city
            ORDER BY leads DESC
            LIMIT 40
            """,
            *owner_params,
        )

        by_gbp = await self._db.all(
            f"""
            SELECT COALESCE(NULLIF(b.gbp_claim_status, ''), 'unknown') AS gbp_claim_status,
                   COUNT(*) AS leads,
                   SUM(CASE WHEN b.lifecycle_status IN ({booked_in}) THEN 1 ELSE 0 END) AS booked
            FROM businesses b
            WHERE {owner_sql}
            GROUP BY gbp_claim_status
            """,
            *owner_params,
        )

        by_score = await self._db.all(
            f"""
            SELECT CASE
                     WHEN ls.overall_score >= 0.8 THEN '0.8+'
                     WHEN ls.overall_score >= 0.6 THEN '0.6-0.8'
                     WHEN ls.overall_score >= 0.4 THEN '0.4-0.6'
                     ELSE '<0.4'
                   END AS score_band,
                   COUNT(*) AS leads,
                   SUM(CASE WHEN b.lifecycle_status IN ({booked_in}) THEN 1 ELSE 0 END) AS booked
            FROM lead_scores ls
            JOIN businesses b ON b.id = ls.business_id
            WHERE {owner_sql}
            GROUP BY score_band
            ORDER BY score_band DESC
            """,
            *owner_params,
        )

        return {
            "byIndustry": by_industry,
            "byGeo": by_geo,
            "byGbp": by_gbp,
            "byScore": by_score,
        }

    async def angles(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        # Phase 3: outreach_handoffs join deferred — engaged/booked stay 0.
        owner_sql, owner_params = self._owner_clause(owner_user_id)
        rows = await self._db.all(
            f"""
            SELECT COALESCE(NULLIF(d.angle, ''), 'unknown') AS angle,
                   COUNT(DISTINCT d.business_id) AS dossiers,
                   0 AS engaged,
                   0 AS booked
            FROM lead_dossiers d
            JOIN businesses b ON b.id = d.business_id
            WHERE {owner_sql}
            GROUP BY angle
            ORDER BY booked DESC, engaged DESC
            LIMIT 40
            """,
            *owner_params,
        )
        return {"angles": rows}

    async def costs(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        # provider_usage has no business FK — leave global for all viewers.
        usage = await self._db.all(
            """
            SELECT provider,
                   SUM(credits_used) AS units,
                   SUM(estimated_cost_usd) AS cost_usd,
                   COUNT(*) AS events
            FROM provider_usage
            WHERE operation != 'free_tier'
            GROUP BY provider
            ORDER BY units DESC
            """
        )

        qualified_in = ", ".join(f"'{s}'" for s in _QUALIFIED_PLUS)
        owner_sql, owner_params = self._owner_clause(owner_user_id)
        qualified = await self._db.first(
            f"""
            SELECT COUNT(*) AS count FROM businesses b
            WHERE b.lifecycle_status IN ({qualified_in}) AND {owner_sql}
            """,
            *owner_params,
        )

        # Phase 3: outreach_handoffs table does not exist yet.
        booked_calls = 0
        many_reach_pushes = 0

        return {
            "providerUsage": usage,
            "qualifiedLeads": int(qualified["count"]) if qualified else 0,
            "bookedCalls": booked_calls,
            "manyReachPushes": many_reach_pushes,
            "notes": {
                "voiceUsdPerMin": 0.012,
                "manyReachCreditsMonthly": 10000,
            },
        }

    async def weekly_digest(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        funnel = await self.funnel(owner_user_id=owner_user_id)
        segments = await self.segments(owner_user_id=owner_user_id)
        angles = await self.angles(owner_user_id=owner_user_id)
        costs = await self.costs(owner_user_id=owner_user_id)

        top_angles = [
            f"{a.get('angle')}: {a.get('booked') or 0} booked / {a.get('engaged') or 0} engaged"
            for a in (angles.get("angles") or [])[:5]
        ]

        learnings = [
            f"Qualified leads: {costs['qualifiedLeads']}",
            f"Booked/won handoffs: {costs['bookedCalls']}",
            f"ManyReach pushes: {costs['manyReachPushes']}",
        ]
        if top_angles:
            learnings.append(f"Top angles — {'; '.join(top_angles)}")
        else:
            learnings.append(
                "No angle attribution yet — generate dossiers and run outreach."
            )

        return {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "funnel": funnel,
            "segments": segments,
            "angles": angles,
            "costs": costs,
            "learnings": learnings,
            "atlasFeedbackHint": (
                "Paste learnings into Atlas ICP generate prompt to sharpen the next ICP version."
            ),
        }


def create_insights_service(env: Any) -> InsightsService:
    return InsightsService(env)
