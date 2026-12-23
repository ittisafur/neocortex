"""Per-business AI analysis orchestration.

Ported from `AnalysisService.runAnalyze` in
`scout-legacy/apps/api/src/services/analysis.ts` — no Queues, no
`workspace_id`, no job progress writes (Workflow + generic `jobs` harness
own status, same as `discovery.py` / `research.py`).

Lifecycle: `analyzing` while running; on success `qualified` if overall
score >= 60 else `discovered` (matches TS — not a separate disqualified
status).
"""

from __future__ import annotations

import json
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.llm.router import route
from neocortex.scout.ai_analysis import analyze_website
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD, after_analysis
from neocortex.scout.scoring import compute_transparent_score, icp_fit_with_review_cap


async def _target_customer(db: D1, business_id: str) -> dict[str, Any]:
    """Who the lead's newest campaign is looking for: its ICP when it has one,
    otherwise the industry and description typed on the campaign."""
    campaign = await db.first(
        """
        SELECT c.industry, c.description, c.atlas_icp_json
        FROM campaign_leads cl JOIN campaigns c ON c.id = cl.campaign_id
        WHERE cl.business_id = ? ORDER BY cl.added_at DESC LIMIT 1
        """,
        business_id,
    )
    if not campaign:
        return {}
    try:
        icp = json.loads(campaign.get("atlas_icp_json") or "{}")
    except (TypeError, ValueError):
        icp = {}
    target: dict[str, Any] = {
        "campaign_industry": campaign.get("industry") or "",
        "campaign_description": str(campaign.get("description") or "")[:600],
    }
    if isinstance(icp, dict):
        for key in (
            "target_industries",
            "geographies",
            "company_size_signals",
            "disqualifiers",
        ):
            if icp.get(key):
                target[key] = icp[key]
    return {k: v for k, v in target.items() if v}



def _signals_from_research(research: dict[str, Any]) -> dict[str, Any]:
    raw = research.get("signals_json") or "{}"
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _evidence_from_research(research: dict[str, Any], signals: dict[str, Any]) -> list[str]:
    evidence = signals.get("evidence")
    if isinstance(evidence, list):
        return [str(e) for e in evidence]
    raw = research.get("evidence_json") or "[]"
    try:
        parsed = json.loads(raw)
        return [str(e) for e in parsed] if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


async def run_business_analysis(
    env: Any, business_id: str, force: bool = False
) -> dict[str, Any]:
    """Port of `AnalysisService.runAnalyze` core logic.

    `force` is accepted for API parity with enqueue payloads; analysis has
    no TTL cache in the TS source, so it always re-runs when called.
    """
    del force  # accepted for signature parity; no TTL gate in TS runAnalyze
    db = D1(env.DB)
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
            icp_fit=icp_fit_with_review_cap(
                analysis.get("icp_fit"),
                business.get("review_count") or 0,
                target.get("company_size_signals"),
            ),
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
        await businesses.set_lifecycle_status(
            business_id, after_analysis(previous_lifecycle, qualified)
        )
        if not qualified:
            # An old note must not stay ready after the lead is rejected.
            dossier = await LeadDossiersRepo(db).get_by_business_id(business_id)
            if dossier and dossier.get("status") == "ready":
                await LeadDossiersRepo(db).set_status(business_id, "stale")

        await research_repo.upsert(
            business_id, research_summary=str(analysis.get("summary") or "")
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
