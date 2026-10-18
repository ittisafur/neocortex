"""Lead dossier generation via Workers AI.

Ported from `DossierService.runGenerate` in
`scout-legacy/apps/api/src/services/dossier.ts`.

ICP preference: load live ICP via `campaigns.atlas_icp_id` → `icps` table
when present; fall back to `campaigns.atlas_icp_json` snapshot. Always
persist both `icp_id` and `icp_snapshot_json` for audit.
"""

from __future__ import annotations

import json
from typing import Any

from neocortex.db.d1 import D1, _to_py
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.knowledge.icp_generation import extract_json
from neocortex.llm.router import route

_MAX_TOKENS = 800
_DOSSIER_SYSTEM = (
    "You write short outbound sales personalization for local B2B. Return ONLY JSON: "
    "{ angle, call_opener, email_snippet, talk_track: string[] }. "
    "Keep call_opener under 40 words. email_snippet under 80 words. talk_track 3-5 bullets."
)


def _extract_message_text(result: Any) -> str:
    result = _to_py(result)
    if isinstance(result, dict):
        choices = result.get("choices")
        if choices:
            first = choices[0]
            message = (
                first.get("message") if isinstance(first, dict) else getattr(first, "message", None)
            )
            content = (
                message.get("content")
                if isinstance(message, dict)
                else getattr(message, "content", None)
            )
            if content:
                return str(content)
        return str(result.get("response") or "")
    choices = getattr(result, "choices", None)
    if choices:
        first = choices[0]
        message = getattr(first, "message", None)
        content = getattr(message, "content", None)
        if content:
            return str(content)
    return str(getattr(result, "response", "") or "")


async def _run_workers_ai(env: Any, model: str, messages: list[dict]) -> str:
    result = await env.AI.run(model, {"messages": messages, "max_tokens": _MAX_TOKENS})
    return _extract_message_text(result)


async def _resolve_icp(
    db: D1, campaign_id: str
) -> tuple[str, dict[str, Any], list[str], str, str]:
    """Returns `(icp_id, icp_snapshot, messaging_angles, call_opener_hint, email_opener_hint)`."""
    if not campaign_id:
        return "", {}, [], "", ""

    campaign = await CampaignsRepo(db).get(campaign_id)
    if not campaign:
        return "", {}, [], "", ""

    icp_id = str(campaign.get("atlas_icp_id") or "")
    icp_snapshot: dict[str, Any] = {}

    if icp_id:
        icp_row = await IcpsRepo(db).get(icp_id)
        if icp_row and isinstance(icp_row.get("icp"), dict):
            icp_snapshot = dict(icp_row["icp"])

    if not icp_snapshot:
        raw = campaign.get("atlas_icp_json")
        if isinstance(raw, dict):
            icp_snapshot = raw
        elif isinstance(raw, str) and raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    icp_snapshot = parsed
            except (TypeError, ValueError):
                icp_snapshot = {}

    messaging_angles = (
        [str(a) for a in icp_snapshot.get("messaging_angles") or []]
        if isinstance(icp_snapshot.get("messaging_angles"), list)
        else []
    )
    call_opener_hint = str(icp_snapshot.get("call_opener") or "")
    email_opener_hint = str(icp_snapshot.get("email_opener") or "")
    return icp_id, icp_snapshot, messaging_angles, call_opener_hint, email_opener_hint


async def run_generate_dossier(
    env: Any, business_id: str, campaign_id: str = "", force: bool = False
) -> dict[str, Any]:
    """Port of `DossierService.runGenerate` (+ skip-if-ready from enqueue)."""
    db = D1(env.DB)
    businesses = BusinessesRepo(db)
    dossiers = LeadDossiersRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")

    if not force:
        existing = await dossiers.get_by_business_id(business_id)
        if existing and existing.get("status") == "ready":
            return {"skipped": True, "dossier": existing}

    resolved_campaign_id = campaign_id or ""
    if not resolved_campaign_id:
        lead = await db.first(
            """
            SELECT campaign_id FROM campaign_leads
            WHERE business_id = ? ORDER BY added_at DESC LIMIT 1
            """,
            business_id,
        )
        if lead:
            resolved_campaign_id = str(lead.get("campaign_id") or "")

    (
        icp_id,
        icp_snapshot,
        messaging_angles,
        call_opener_hint,
        email_opener_hint,
    ) = await _resolve_icp(db, resolved_campaign_id)

    pains = await PainPointsRepo(db).list_for_business(business_id)
    opps = await OpportunitiesRepo(db).list_for_business(business_id)
    score_row = await LeadScoresRepo(db).get_by_business_id(business_id)
    contact_rows = await ContactsRepo(db).list_for_business(business_id)

    gbp_gaps: list[str] = []
    if (business.get("gbp_claim_status") or "") == "unclaimed":
        gbp_gaps.append("Google Business Profile appears unclaimed")
    review_count = int(business.get("review_count") or 0)
    if review_count < 10:
        gbp_gaps.append(f"Low review count ({review_count})")
    rating = business.get("rating")
    if rating is not None and float(rating or 0) > 0 and float(rating) < 4:
        gbp_gaps.append(f"Rating below 4.0 ({rating})")
    if not business.get("website_url"):
        gbp_gaps.append("No website URL on listing")

    primary = contact_rows[0] if contact_rows else None
    contact_json = (
        {
            "full_name": primary.get("full_name") or "",
            "first_name": primary.get("first_name") or "",
            "email": primary.get("email") or "",
            "phone": primary.get("phone") or "",
            "title": primary.get("title") or "",
            "email_status": primary.get("email_status") or "",
        }
        if primary
        else None
    )

    plans = [p for p in route("dossier") if p.provider == "workers-ai"]
    if not plans:
        raise ValueError("no workers-ai tier available for dossier")
    model = plans[0].model

    user_prompt = json.dumps(
        {
            "business": {
                "name": business.get("name") or "",
                "industry": business.get("industry") or "",
                "city": business.get("city") or "",
                "state": business.get("state") or "",
                "website": business.get("website_url") or "",
                "rating": business.get("rating") or 0,
                "review_count": review_count,
                "gbp_claim_status": business.get("gbp_claim_status") or "",
            },
            "score": (score_row or {}).get("overall_score"),
            "pain_points": [
                {"title": p.get("title"), "description": p.get("description")} for p in pains
            ],
            "opportunities": [
                {"title": o.get("title"), "description": o.get("description")} for o in opps
            ],
            "gbp_gaps": gbp_gaps,
            "messaging_angles": messaging_angles,
            "call_opener_hint": call_opener_hint,
            "email_opener_hint": email_opener_hint,
            "contact": contact_json,
        }
    )

    try:
        raw = await _run_workers_ai(
            env,
            model,
            [
                {"role": "system", "content": _DOSSIER_SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
        )
    except Exception as exc:
        raise ValueError(f"Workers AI call failed for dossier: {exc}") from exc

    try:
        parsed = extract_json(raw)
    except ValueError:
        parsed = {}

    talk_track = parsed.get("talk_track") if isinstance(parsed, dict) else None
    if not isinstance(talk_track, list):
        talk_track = gbp_gaps[:3]
    else:
        talk_track = [str(t) for t in talk_track]

    biz_name = business.get("name") or "this business"
    dossier = await dossiers.upsert(
        business_id,
        campaign_id=resolved_campaign_id,
        status="ready",
        angle=str(parsed.get("angle") or (messaging_angles[0] if messaging_angles else "online visibility")),
        call_opener=str(
            parsed.get("call_opener")
            or call_opener_hint
            or f"Hi — quick question about {biz_name}."
        ),
        email_snippet=str(
            parsed.get("email_snippet")
            or email_opener_hint
            or f"Noticed a few gaps in how {biz_name} shows up online."
        ),
        talk_track=talk_track,
        gbp_gaps=gbp_gaps,
        pain_summary=[str(p.get("title") or "") for p in pains][:5],
        opportunity_summary=[str(o.get("title") or "") for o in opps][:5],
        contact=contact_json,
        icp_id=icp_id,
        icp_snapshot=icp_snapshot or None,
        raw_json=raw,
    )

    await businesses.set_lifecycle_status(business_id, "outreach_ready")

    return {"ok": True, "skipped": False, "dossier": dossier}
