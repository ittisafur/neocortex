"""Lead dossier generation via the LLM router.

Ported from `DossierService.runGenerate` in
`scout-legacy/apps/api/src/services/dossier.ts`.

ICP preference: load live ICP via `campaigns.atlas_icp_id` → `icps` table
when present; fall back to `campaigns.atlas_icp_json` snapshot. Always
persist both `icp_id` and `icp_snapshot_json` for audit.

Live calls: OpenRouter → Workers AI (`neocortex.llm.complete.chat_complete`).
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select

from neocortex.db.models import CampaignLead
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.session import Database
from neocortex.knowledge.icp_generation import extract_json
from neocortex.obs import error_text
from neocortex.scout.pipeline_schemas import DossierLlmOutput, load_json_object, load_signals
from neocortex.llm.complete import chat_complete
from neocortex.llm.prompts import seller_framing
from neocortex.scout.lifecycle import ACTED, QUALIFY_THRESHOLD

_MAX_TOKENS = 800
_DOSSIER_SYSTEM = (
    "You write short, plain outreach notes to one local business. Open with one specific fact from the supplied data about this business. Never state a problem the data does not show, never offer something it already has, and never invent products, integrations, results or timelines. Do not state ratings, hours, results, timelines, past clients or percentages unless they appear in the supplied data. If there is no first name, write 'Hi there'; never output brackets. Write a new angle for this business; do not copy messaging_angles. "
    "Return ONLY JSON: "
    "{ angle, call_opener, email_snippet, talk_track: string[] }. "
    "Keep call_opener under 40 words. email_snippet under 80 words. talk_track 3-5 bullets."
)
_PLACEHOLDER_RE = re.compile(r"\[[^\[\]]+\]")
_GREETING_PLACEHOLDER_RE = re.compile(
    r"^(?:(?:hi|hello|hey|dear)\s+)?\[[^\[\]]+\]", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?")
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}\b)")
_STAR_RE = re.compile(r"\bstars?\b|★", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _without_placeholders(text: str, fallback: str) -> str:
    """Drop leftover `[Placeholder]` tokens: a leading greeting becomes
    'Hi there'; anything else falls back to a claim-free line."""
    if not _PLACEHOLDER_RE.search(text):
        return text
    replaced = _GREETING_PLACEHOLDER_RE.sub("Hi there", text, count=1)
    if _PLACEHOLDER_RE.search(replaced):
        return fallback
    return replaced


def _norm_num(token: str) -> str:
    try:
        value = float(token)
    except ValueError:
        return token
    return str(int(value)) if value == int(value) else str(value)


def _payload_numbers(payload: str) -> set[str]:
    return {_norm_num(match.group(0)) for match in _NUMBER_RE.finditer(payload or "")}


def _has_unsupported_claim(text: str, payload: str, biz_name: str) -> bool:
    """True when a note states a number, percent or star that the payload lacks."""
    scan = _THOUSANDS_RE.sub("", text or "")
    if biz_name:
        scan = re.sub(re.escape(biz_name), " ", scan, flags=re.IGNORECASE)
    allowed = _payload_numbers(payload)
    if _STAR_RE.search(scan):
        stars = [_norm_num(m.group(0)) for m in _NUMBER_RE.finditer(scan)]
        if not stars or any(n not in allowed for n in stars):
            return True
    for match in _NUMBER_RE.finditer(scan):
        if _norm_num(match.group(0)) not in allowed:
            return True
    return False


def _drop_unsupported_sentences(
    text: str, payload: str, biz_name: str, fallback: str
) -> str:
    parts = [p for p in _SENTENCE_RE.split((text or "").strip()) if p]
    kept = [p for p in parts if not _has_unsupported_claim(p, payload, biz_name)]
    return " ".join(kept).strip() or fallback


def dossier_system(seller: dict[str, Any] | None) -> str:
    """`_DOSSIER_SYSTEM` plus the seller's voice (I vs we) when the campaign's
    company profile is known; neutral otherwise."""
    if not seller:
        return _DOSSIER_SYSTEM
    framing = seller_framing(seller.get("kind") or "freelancer", seller.get("name") or "")
    return f"{_DOSSIER_SYSTEM} Write call_opener, email_snippet and talk_track as the seller. {framing}"


async def _resolve_seller(
    db: Database, campaign_id: str, icp_id: str
) -> dict[str, Any] | None:
    """The company profile selling to this lead: the campaign's
    `atlas_profile_id`, else the profile that owns the campaign's ICP."""
    profile_id = ""
    if campaign_id:
        campaign = await CampaignsRepo(db).get(campaign_id)
        profile_id = str((campaign or {}).get("atlas_profile_id") or "")
    if not profile_id and icp_id:
        icp_row = await IcpsRepo(db).get(icp_id)
        profile_id = str((icp_row or {}).get("profile_id") or "")
    if not profile_id:
        return None
    return await ProfilesRepo(db).get(profile_id)


async def _resolve_icp(
    db: Database, campaign_id: str
) -> tuple[str, dict[str, Any], list[str]]:
    """Returns `(icp_id, icp_snapshot, messaging_angles)`."""
    if not campaign_id:
        return "", {}, []

    campaign = await CampaignsRepo(db).get(campaign_id)
    if not campaign:
        return "", {}, []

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
            icp_snapshot = load_json_object(raw)

    messaging_angles = (
        [str(a) for a in icp_snapshot.get("messaging_angles") or []]
        if isinstance(icp_snapshot.get("messaging_angles"), list)
        else []
    )
    return icp_id, icp_snapshot, messaging_angles


async def run_generate_dossier(
    env: Any, business_id: str, campaign_id: str = "", force: bool = False
) -> dict[str, Any]:
    """Port of `DossierService.runGenerate` (+ skip-if-ready from enqueue)."""
    db = Database(env.DB)
    businesses = BusinessesRepo(db)
    dossiers = LeadDossiersRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")

    score_row = await LeadScoresRepo(db).get_by_business_id(business_id)
    existing = await dossiers.get_by_business_id(business_id)
    rejected = (
        score_row is not None
        and float(score_row.get("overall_score") or 0) < QUALIFY_THRESHOLD
    )
    research_row = await BusinessResearchRepo(db).get_by_business_id(business_id)
    research_failed = bool(research_row) and research_row.get("research_status") == "failed"
    # A failed re-read must not keep offering yesterday's note as ready.
    if research_failed and not force:
        if existing and existing.get("status") == "ready":
            await dossiers.set_status(business_id, "stale")
            existing = await dossiers.get_by_business_id(business_id)
        return {"skipped": True, "reason": "research_failed", "dossier": existing}

    # Automatic runs refuse a rejected lead; a person pressing the button still gets a note.
    if rejected and not force:
        if existing and existing.get("status") == "ready":
            await dossiers.set_status(business_id, "stale")
            existing = await dossiers.get_by_business_id(business_id)
        return {"skipped": True, "reason": "not_qualified", "dossier": existing}

    if not force and existing and existing.get("status") == "ready":
        scored_at = str((score_row or {}).get("scored_at") or "")
        note_at = str(existing.get("updated_at") or "")
        # A later re-score needs a new note; an older note is not current.
        if not scored_at or note_at >= scored_at:
            return {"skipped": True, "dossier": existing}

    resolved_campaign_id = campaign_id or ""
    if not resolved_campaign_id:
        with db.session() as session:
            campaign_from_lead = session.scalars(
                select(CampaignLead.campaign_id)
                .where(CampaignLead.business_id == business_id)
                .order_by(CampaignLead.added_at.desc())
                .limit(1)
            ).first()
        if campaign_from_lead:
            resolved_campaign_id = str(campaign_from_lead or "")

    icp_id, icp_snapshot, messaging_angles = await _resolve_icp(
        db, resolved_campaign_id
    )

    seller = await _resolve_seller(db, resolved_campaign_id, icp_id)

    pains = await PainPointsRepo(db).list_for_business(business_id)
    opps = await OpportunitiesRepo(db).list_for_business(business_id)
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

    research = research_row
    headings: list[str] = []
    if research and research.get("signals_json"):
        parsed_signals = load_signals(research["signals_json"])
        raw_headings = parsed_signals.get("headings")
        if isinstance(raw_headings, list):
            headings = [str(h) for h in raw_headings[:15] if h]
    website_signals = {
        "has_booking": bool((research or {}).get("has_booking")),
        "has_contact_form": bool((research or {}).get("has_contact_form")),
        "has_chat": bool((research or {}).get("has_chat")),
        "has_online_payment": bool((research or {}).get("has_online_payment")),
        "ssl_enabled": bool((research or {}).get("ssl_enabled")),
        "title": str((research or {}).get("website_title") or ""),
        "headings": headings,
    }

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
            "website_signals": website_signals,
            "contact": contact_json,
        }
    )

    messages = [
        {"role": "system", "content": dossier_system(seller)},
        {"role": "user", "content": user_prompt},
    ]
    try:
        raw, _ = await chat_complete(
            env,
            task="dossier",
            messages=messages,
            max_tokens=_MAX_TOKENS,
            operation="dossier",
        )
    except Exception as exc:
        raise ValueError(f"LLM call failed for dossier: {error_text(exc)}") from exc

    try:
        parsed_raw = extract_json(raw)
    except ValueError:
        parsed_raw = {}
    parsed = (
        DossierLlmOutput.model_validate(parsed_raw)
        if isinstance(parsed_raw, dict)
        else None
    )

    biz_name = business.get("name") or "this business"
    note_bits = []
    if parsed is not None:
        note_bits = [
            str(parsed.angle or ""),
            str(parsed.call_opener or ""),
            str(parsed.email_snippet or ""),
            *[str(t) for t in (parsed.talk_track or []) if t],
        ]
    if any(_has_unsupported_claim(bit, user_prompt, biz_name) for bit in note_bits):
        try:
            raw, _ = await chat_complete(
                env,
                task="dossier",
                messages=messages
                + [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": (
                            "Rewrite using only facts in the supplied data. "
                            "Do not state ratings, hours, results, timelines, "
                            "past clients, percentages or other numbers that "
                            "are not in that data."
                        ),
                    },
                ],
                max_tokens=_MAX_TOKENS,
                operation="dossier_retry",
            )
            retried = extract_json(raw)
            parsed = (
                DossierLlmOutput.model_validate(retried)
                if isinstance(retried, dict)
                else None
            )
        except Exception:
            pass

    talk_track = parsed.talk_track if parsed is not None else None
    if not isinstance(talk_track, list):
        talk_track = gbp_gaps[:3]
    else:
        talk_track = [str(t) for t in talk_track]

    angle_fallback = "a short note for this business"
    call_fallback = f"Hi there — a quick note about {biz_name}."
    email_fallback = f"Hi there — a short note for {biz_name}."
    talk_fallback = gbp_gaps[:3]
    angle = _drop_unsupported_sentences(
        _without_placeholders(
            str((parsed.angle if parsed is not None else "") or angle_fallback), angle_fallback
        ),
        user_prompt,
        biz_name,
        angle_fallback,
    )
    call_opener = _drop_unsupported_sentences(
        _without_placeholders(
            str((parsed.call_opener if parsed is not None else "") or call_fallback), call_fallback
        ),
        user_prompt,
        biz_name,
        call_fallback,
    )
    email_snippet = _drop_unsupported_sentences(
        _without_placeholders(
            str((parsed.email_snippet if parsed is not None else "") or email_fallback), email_fallback
        ),
        user_prompt,
        biz_name,
        email_fallback,
    )
    talk_track = [
        _drop_unsupported_sentences(
            _without_placeholders(str(t), ""), user_prompt, biz_name, ""
        )
        for t in talk_track
    ]
    talk_track = [t for t in talk_track if t] or talk_fallback
    dossier = await dossiers.upsert(
        business_id,
        campaign_id=resolved_campaign_id,
        status="ready",
        angle=angle,
        call_opener=call_opener,
        email_snippet=email_snippet,
        talk_track=talk_track,
        gbp_gaps=gbp_gaps,
        pain_summary=[str(p.get("title") or "") for p in pains][:5],
        opportunity_summary=[str(o.get("title") or "") for o in opps][:5],
        contact=contact_json,
        icp_id=icp_id,
        icp_snapshot=icp_snapshot or None,
        raw_json=raw,
    )

    current = (business.get("lifecycle_status") or "").lower()
    if current not in ACTED:
        await businesses.set_lifecycle_status(business_id, "outreach_ready")

    return {"ok": True, "skipped": False, "dossier": dossier}
