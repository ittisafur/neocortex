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

from sqlalchemy import case, exists, func, literal, select

from neocortex.db.models import (
    Business,
    Campaign,
    CampaignLead,
    LeadDossier,
    LeadScore,
    ProviderUsage,
)
from neocortex.db.session import Database
from neocortex.scout.lifecycle import QUALIFIED_STAGES

# Lifecycle buckets used by segment / cost aggregations (lowercase DB values).
_ENGAGED = ("replied", "meeting_booked", "won")
_BOOKED = ("meeting_booked", "won")


def _owned_by(owner_user_id: str):
    return exists(
        select(CampaignLead.business_id)
        .join(Campaign, Campaign.id == CampaignLead.campaign_id)
        .where(
            CampaignLead.business_id == Business.id,
            Campaign.created_by_user_id == owner_user_id,
        )
    )


def _blank_as_unknown(column: Any):
    return func.coalesce(func.nullif(column, ""), "unknown")


def _mapping_rows(rows: Any) -> list[dict[str, Any]]:
    return [dict(row._mapping) for row in rows]


def _owner_angle(raw: Any) -> str:
    key = str(raw or "").strip()
    known = {
        "gbp_gap": "Weak Google listing",
        "speed_to_lead": "Slow follow-up",
        "unknown": "Unknown",
    }
    if key in known:
        return known[key]
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Unknown"


def _learning_angle(row: dict[str, Any]) -> str:
    label = _owner_angle(row.get("angle"))
    leads = int(row.get("dossiers") or 0)
    bits = ["1 lead" if leads == 1 else f"{leads} leads"]
    engaged = int(row.get("engaged") or 0)
    booked = int(row.get("booked") or 0)
    if engaged:
        bits.append("1 engaged" if engaged == 1 else f"{engaged} engaged")
    if booked:
        bits.append("1 booked" if booked == 1 else f"{booked} booked")
    return f"{label}: {', '.join(bits)}"


class InsightsService:
    def __init__(self, env: Any) -> None:
        self._db = Database(env.DB)

    def _owner_filter(self, owner_user_id: str | None):
        if not owner_user_id:
            return None
        return _owned_by(owner_user_id)

    async def funnel(
        self,
        campaign_id: str | None = None,
        *,
        owner_user_id: str | None = None,
    ) -> dict[str, Any]:
        owner = self._owner_filter(owner_user_id)
        count = func.count().label("count")
        stage = Business.lifecycle_status.label("stage")
        if campaign_id:
            stmt = (
                select(stage, count)
                .select_from(Business)
                .join(CampaignLead, CampaignLead.business_id == Business.id)
                .where(CampaignLead.campaign_id == campaign_id)
                .group_by(Business.lifecycle_status)
                .order_by(count.desc())
            )
        else:
            stmt = (
                select(stage, count)
                .select_from(Business)
                .group_by(Business.lifecycle_status)
                .order_by(count.desc())
            )
        if owner is not None:
            stmt = stmt.where(owner)
        with self._db.session() as session:
            stages = _mapping_rows(session.execute(stmt).all())

        # Phase 3: outreach_handoffs table does not exist yet.
        handoffs: list[dict[str, Any]] = []

        return {
            "lifecycle": stages,
            "handoffs": handoffs,
            "campaignId": campaign_id or None,
        }

    async def segments(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        owner = self._owner_filter(owner_user_id)
        engaged = func.sum(
            case((Business.lifecycle_status.in_(_ENGAGED), 1), else_=0)
        ).label("engaged")
        booked = func.sum(
            case((Business.lifecycle_status.in_(_BOOKED), 1), else_=0)
        ).label("booked")
        leads = func.count().label("leads")

        industry = _blank_as_unknown(Business.industry).label("industry")
        by_industry_stmt = (
            select(industry, leads, engaged, booked)
            .select_from(Business)
            .group_by(Business.industry)
            .order_by(leads.desc())
            .limit(30)
        )
        state = _blank_as_unknown(Business.state).label("state")
        city = _blank_as_unknown(Business.city).label("city")
        by_geo_stmt = (
            select(state, city, leads, booked)
            .select_from(Business)
            .group_by(Business.state, Business.city)
            .order_by(leads.desc())
            .limit(40)
        )
        gbp = _blank_as_unknown(Business.gbp_claim_status).label("gbp_claim_status")
        by_gbp_stmt = (
            select(gbp, leads, booked)
            .select_from(Business)
            .group_by(Business.gbp_claim_status)
        )
        score_band = case(
            (LeadScore.overall_score >= 0.8, "0.8+"),
            (LeadScore.overall_score >= 0.6, "0.6-0.8"),
            (LeadScore.overall_score >= 0.4, "0.4-0.6"),
            else_="<0.4",
        ).label("score_band")
        by_score_stmt = (
            select(score_band, leads, booked)
            .select_from(LeadScore)
            .join(Business, Business.id == LeadScore.business_id)
            .group_by(score_band)
            .order_by(score_band.desc())
        )
        if owner is not None:
            by_industry_stmt = by_industry_stmt.where(owner)
            by_geo_stmt = by_geo_stmt.where(owner)
            by_gbp_stmt = by_gbp_stmt.where(owner)
            by_score_stmt = by_score_stmt.where(owner)

        with self._db.session() as session:
            by_industry = _mapping_rows(session.execute(by_industry_stmt).all())
            by_geo = _mapping_rows(session.execute(by_geo_stmt).all())
            by_gbp = _mapping_rows(session.execute(by_gbp_stmt).all())
            by_score = _mapping_rows(session.execute(by_score_stmt).all())

        return {
            "byIndustry": by_industry,
            "byGeo": by_geo,
            "byGbp": by_gbp,
            "byScore": by_score,
        }

    async def angles(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        # Phase 3: outreach_handoffs join deferred — engaged/booked stay 0.
        owner = self._owner_filter(owner_user_id)
        angle = _blank_as_unknown(LeadDossier.angle).label("angle")
        dossiers = func.count(func.distinct(LeadDossier.business_id)).label("dossiers")
        booked = literal(0).label("booked")
        engaged = literal(0).label("engaged")
        stmt = (
            select(angle, dossiers, engaged, booked)
            .select_from(LeadDossier)
            .join(Business, Business.id == LeadDossier.business_id)
            .group_by(LeadDossier.angle)
            .order_by(booked.desc(), engaged.desc())
            .limit(40)
        )
        if owner is not None:
            stmt = stmt.where(owner)
        with self._db.session() as session:
            rows = _mapping_rows(session.execute(stmt).all())
        return {"angles": rows}

    async def costs(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        # provider_usage has no business FK — leave global for all viewers.
        usage_stmt = (
            select(
                ProviderUsage.provider.label("provider"),
                func.sum(ProviderUsage.credits_used).label("units"),
                func.sum(ProviderUsage.estimated_cost_usd).label("cost_usd"),
                func.count().label("events"),
            )
            .where(ProviderUsage.operation != "free_tier")
            .group_by(ProviderUsage.provider)
            .order_by(func.sum(ProviderUsage.credits_used).desc())
        )
        owner = self._owner_filter(owner_user_id)
        qualified_stmt = (
            select(func.count().label("count"))
            .select_from(Business)
            .where(Business.lifecycle_status.in_(QUALIFIED_STAGES))
        )
        if owner is not None:
            qualified_stmt = qualified_stmt.where(owner)

        with self._db.session() as session:
            usage = _mapping_rows(session.execute(usage_stmt).all())
            qualified_row = session.execute(qualified_stmt).first()
            qualified = dict(qualified_row._mapping) if qualified_row is not None else None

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
            _learning_angle(a) for a in (angles.get("angles") or [])[:5]
        ]

        qualified = int(costs["qualifiedLeads"] or 0)
        learnings = [
            "1 qualified lead so far."
            if qualified == 1
            else f"{qualified} qualified leads so far."
        ]
        booked = int(costs["bookedCalls"] or 0)
        if booked:
            learnings.append("1 booked call." if booked == 1 else f"{booked} booked calls.")
        pushes = int(costs["manyReachPushes"] or 0)
        if pushes:
            learnings.append(
                "1 outreach send." if pushes == 1 else f"{pushes} outreach sends."
            )
        if top_angles:
            learnings.append("Openings that came up most: " + "; ".join(top_angles))
        else:
            learnings.append(
                "No opening lines yet. Read websites and write outreach notes to see what is working."
            )

        return {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "funnel": funnel,
            "segments": segments,
            "angles": angles,
            "costs": costs,
            "learnings": learnings,
            "atlasFeedbackHint": (
                "Use these notes the next time you describe who you sell to, so later searches get sharper."
            ),
        }


def create_insights_service(env: Any) -> InsightsService:
    return InsightsService(env)
