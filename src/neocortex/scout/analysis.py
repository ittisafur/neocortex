"""Per-business AI analysis orchestration.

Ported from `AnalysisService.runAnalyze` in
`scout-legacy/apps/api/src/services/analysis.ts` — no Queues, no
`workspace_id`, no job progress writes (Workflow + generic `jobs` harness
own status, same as `discovery.py` / `research.py`).

Lifecycle: `analyzing` while running. After a brief exists, the verdict
decides status. The old score may qualify a lead only when the brief
model failed. Research starts the brief, so analysis skips it then.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from neocortex.db.models import Campaign, CampaignLead
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.lead_briefs import LeadBriefsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.db.session import Database
from neocortex.llm.router import route
from neocortex.scout.ai_analysis import analyze_website
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD, after_analysis, after_brief
from neocortex.scout.pipeline_schemas import (
    AtlasIcpColumn,
    load_json_list,
    load_json_object,
    load_signals,
)
from neocortex.scout.schemas import load_campaign_json
from neocortex.scout.scoring import compute_transparent_score


async def _target_customer(db: Database, business_id: str) -> dict[str, Any]:
    """Who the lead's newest campaign is looking for: its ICP when it has one,
    otherwise the industry and description typed on the campaign."""
    with db.session() as session:
        row = session.execute(
            select(
                Campaign.industry,
                Campaign.description,
                Campaign.atlas_icp_json,
                Campaign.filters_json,
            )
            .join(CampaignLead, Campaign.id == CampaignLead.campaign_id)
            .where(CampaignLead.business_id == business_id)
            .order_by(CampaignLead.added_at.desc())
            .limit(1)
        ).first()
    if not row:
        return {}
    icp = AtlasIcpColumn.model_validate(load_json_object(row.atlas_icp_json or "{}"))
    campaign_industry = row.industry or ""
    filters = load_campaign_json(row.filters_json or "{}", {})
    stored = filters.get("industries") if isinstance(filters, dict) else None
    if isinstance(stored, list):
        niches = [item for item in stored if isinstance(item, str) and item]
        if len(niches) >= 2:
            campaign_industry = " or ".join(niches)
    target: dict[str, Any] = {
        "campaign_industry": campaign_industry,
        "campaign_description": str(row.description or "")[:600],
    }
    for key in (
        "target_industries",
        "geographies",
        "company_size_signals",
        "disqualifiers",
    ):
        value = getattr(icp, key)
        if value:
            target[key] = value
    return {k: v for k, v in target.items() if v}



def _signals_from_research(research: dict[str, Any]) -> dict[str, Any]:
    return load_signals(research.get("signals_json") or "{}")


def _evidence_from_research(research: dict[str, Any], signals: dict[str, Any]) -> list[str]:
    evidence = signals.get("evidence")
    if isinstance(evidence, list):
        return [str(e) for e in evidence]
    parsed = load_json_list(research.get("evidence_json") or "[]")
    return [str(e) for e in parsed]


async def run_business_analysis(
    env: Any, business_id: str, force: bool = False, *, start_brief: bool = True
) -> dict[str, Any]:
    """Port of `AnalysisService.runAnalyze` core logic.

    `force` is accepted for API parity with enqueue payloads; analysis has
    no TTL cache in the TS source, so it always re-runs when called.
    """
    del force  # accepted for signature parity; no TTL gate in TS runAnalyze
    db = Database(env.DB)
    businesses = BusinessesRepo(db)
    research_repo = BusinessResearchRepo(db)
    pains = PainPointsRepo(db)
    opps = OpportunitiesRepo(db)
    scores_repo = LeadScoresRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")

    research = await research_repo.get_by_business_id(business_id)
    if not research or research.get("research_status") != "completed":
        raise ValueError("Research must be completed before analysis")

    previous_lifecycle = business.get("lifecycle_status") or "discovered"
    await businesses.set_lifecycle_status(business_id, "analyzing")

    try:
        signals = _signals_from_research(research)
        det_scores = {
            "conversion_score": float(research.get("conversion_score") or 0),
            "lead_capture_score": float(research.get("lead_capture_score") or 0),
            "technical_score": float(research.get("technical_score") or 0),
            "mobile_score": float(research.get("mobile_score") or 0),
            "seo_score": float(research.get("seo_score") or 0),
        }

        target = await _target_customer(db, business_id)
        analysis = await analyze_website(
            env,
            {
                "business_name": business.get("name") or "",
                "industry": business.get("industry") or "",
                "signals": {
                    "has_contact_form": bool(research.get("has_contact_form")),
                    "has_booking": bool(research.get("has_booking")),
                    "has_chat": bool(research.get("has_chat")),
                    "has_online_payment": bool(research.get("has_online_payment")),
                    "has_analytics": bool(research.get("has_analytics")),
                    "has_phone_cta": bool(research.get("has_phone_cta")),
                    "has_email_cta": bool(research.get("has_email_cta")),
                    "ssl_enabled": bool(research.get("ssl_enabled")),
                    "technology": research.get("website_technology") or "",
                    "title": research.get("website_title") or "",
                },
                "scores": {
                    "conversion": det_scores["conversion_score"],
                    "lead_capture": det_scores["lead_capture_score"],
                    "technical": det_scores["technical_score"],
                    "mobile": det_scores["mobile_score"],
                    "seo": det_scores["seo_score"],
                },
                "evidence": _evidence_from_research(research, signals),
                "target_customer": target,
                "business_profile": {
                    "city": business.get("city") or "",
                    "state": business.get("state") or "",
                    "country": business.get("country") or "",
                    "google_reviews": business.get("review_count") or 0,
                    "page_headings": (signals.get("headings") or [])[:15],
                    "meta_description": signals.get("meta_description") or "",
                },
            },
        )

        await pains.delete_for_business(business_id)
        await opps.delete_for_business(business_id)
        await pains.insert_many(business_id, analysis.get("pain_points") or [])
        await opps.insert_many(business_id, analysis.get("opportunities") or [])

        opportunities = analysis.get("opportunities") or []
        avg_conf = (
            sum(float(o.get("confidence") or 0) for o in opportunities)
            / len(opportunities)
            if opportunities
            else 0.0
        )

        score = compute_transparent_score(
            industry=business.get("industry") or "",
            has_phone=bool(business.get("phone")),
            has_website=bool(business.get("website_url")),
            signals=signals or None,
            scores=det_scores,
            opportunity_count=len(opportunities),
            avg_opportunity_confidence=avg_conf,
            icp_fit=analysis.get("icp_fit"),
        )

        model_version = ""
        plans = [p for p in route("analysis") if p.provider == "workers-ai"]
        if plans:
            model_version = plans[0].model

        lead_score = await scores_repo.upsert(
            business_id,
            overall_score=score["overall"],
            fit_score=score["fit"],
            need_score=score["need"],
            timing_score=score["timing"],
            contactability_score=score["contactability"],
            service_fit_score=score["service_fit"],
            confidence_score=score["confidence"],
            explanation=score["explanation"],
            model_version=model_version,
        )

        qualified = score["overall"] >= QUALIFY_THRESHOLD
        if not qualified:
            # An old note must not stay ready after the lead is rejected.
            dossier = await LeadDossiersRepo(db).get_by_business_id(business_id)
            if dossier and dossier.get("status") == "ready":
                await LeadDossiersRepo(db).set_status(business_id, "stale")

        await research_repo.upsert(
            business_id, research_summary=str(analysis.get("summary") or "")
        )

        # Restore the pre-analysis status so a later brief sees outreach_ready
        # and acted leads, not `analyzing`.
        await businesses.set_lifecycle_status(business_id, previous_lifecycle)

        brief_row = None
        if start_brief:
            from neocortex.scout.brief_runner import maybe_run_lead_brief

            # Re-analysis with changed input marks a ready brief stale inside
            # maybe_run_lead_brief before regenerating. A brief failure stays here.
            await maybe_run_lead_brief(env, business_id, force=False)
            brief_row = await LeadBriefsRepo(db).get_by_business_id(business_id)
            status = str((brief_row or {}).get("status") or "")
            if status == "ready":
                await businesses.set_lifecycle_status(
                    business_id,
                    after_brief(
                        previous_lifecycle, str((brief_row or {}).get("verdict") or "")
                    ),
                )
            elif status == "failed":
                await businesses.set_lifecycle_status(
                    business_id, after_analysis(previous_lifecycle, qualified)
                )

        return {
            "ok": True,
            "business_id": business_id,
            "score": lead_score,
            "pain_points": await pains.list_for_business(business_id),
            "opportunities": await opps.list_for_business(business_id),
            "summary": analysis.get("summary") or "",
            "qualified": qualified,
        }
    except Exception:
        # Restore prior status so a failed best-effort call from research
        # doesn't leave the business stuck in `analyzing`.
        await businesses.set_lifecycle_status(business_id, previous_lifecycle)
        raise
