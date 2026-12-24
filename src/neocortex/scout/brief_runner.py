"""Store and refresh one lead brief per business.

`scout.lead_brief` is owned by the BRIEF agent. This module loads the
inputs, calls that interface, writes the row atomically, and applies
lifecycle. A failure here is logged by callers and never fails research
or analysis.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from neocortex.db.models import CampaignLead
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.lead_briefs import LeadBriefsRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.session import Database
from neocortex.obs import error_text, log_error
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD, after_analysis, after_brief
from neocortex.scout.pipeline_schemas import load_json_object

_FAILED_RETRY_AFTER = timedelta(hours=24)
_MAX_AUTO_RETRIES = 1


def _lead_brief_mod():
    from neocortex.scout import lead_brief

    return lead_brief


async def _campaign_ids(db: Database, business_id: str) -> list[str]:
    """Campaigns holding this lead, newest first."""
    with db.session() as session:
        rows = session.scalars(
            select(CampaignLead.campaign_id)
            .where(CampaignLead.business_id == business_id)
            .order_by(CampaignLead.added_at.desc())
            .limit(20)
        ).all()
    return [str(row) for row in rows]


async def _seller_context(
    db: Database, business_id: str
) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    """`(campaign_id, profile, icp)` from the newest campaign that names a seller.

    A campaign can be created without a profile. Then the only profile that
    lists services speaks for the seller; with several, nobody is guessed.
    """
    campaign_ids = await _campaign_ids(db, business_id)
    newest = campaign_ids[0] if campaign_ids else ""
    newest_icp: dict[str, Any] | None = None
    for campaign_id in campaign_ids:
        profile, icp = await _profile_and_icp(db, campaign_id)
        if campaign_id == newest:
            newest_icp = icp
        if profile:
            return campaign_id, profile, icp
    offering = [row for row in await ProfilesRepo(db).list() if row.get("services")]
    return newest, offering[0] if len(offering) == 1 else None, newest_icp


async def _profile_and_icp(
    db: Database, campaign_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not campaign_id:
        return None, None
    campaign = await CampaignsRepo(db).get(campaign_id)
    if not campaign:
        return None, None
    icp: dict[str, Any] | None = None
    icp_id = str(campaign.get("atlas_icp_id") or campaign.get("icp_id") or "")
    if icp_id:
        icp_row = await IcpsRepo(db).get(icp_id)
        if icp_row and isinstance(icp_row.get("icp"), dict):
            icp = dict(icp_row["icp"])
    if not icp:
        raw = campaign.get("atlas_icp_json")
        if isinstance(raw, dict) and raw:
            icp = raw
        elif isinstance(raw, str) and raw:
            parsed = load_json_object(raw)
            icp = parsed or None
    profile_id = str(campaign.get("atlas_profile_id") or "")
    if not profile_id and icp_id:
        icp_row = await IcpsRepo(db).get(icp_id)
        profile_id = str((icp_row or {}).get("profile_id") or "")
    profile = await ProfilesRepo(db).get(profile_id) if profile_id else None
    return profile, icp


async def _load_inputs(env: Any, business_id: str) -> dict[str, Any]:
    db = Database(env.DB)
    business = await BusinessesRepo(db).get(business_id)
    if business is None:
        raise ValueError("Business not found")
    research = await BusinessResearchRepo(db).get_by_business_id(business_id)
    contacts = await ContactsRepo(db).list_for_business(business_id)
    enrichment = await BusinessEnrichmentRepo(db).get_by_business_id(business_id)
    campaign_id, profile, icp = await _seller_context(db, business_id)
    return {
        "db": db,
        "business": business,
        "research": research,
        "contacts": contacts,
        "enrichment": enrichment,
        "profile": profile,
        "icp": icp,
        "campaign_id": campaign_id,
    }


def _input_hash(mod: Any, inputs: dict[str, Any]) -> str:
    hasher = getattr(mod, "brief_input_hash", None)
    if not callable(hasher):
        return ""
    try:
        return str(
            hasher(
                business=inputs["business"],
                research=inputs["research"],
                contacts=inputs["contacts"],
                enrichment=inputs["enrichment"],
                profile=inputs["profile"],
                icp=inputs["icp"],
            )
            or ""
        )
    except TypeError:
        return str(
            hasher(
                inputs["business"],
                inputs["research"],
                inputs["contacts"],
                inputs["enrichment"],
                inputs["profile"],
                inputs["icp"],
            )
            or ""
        )


def _auto_retries(existing: dict[str, Any] | None) -> int:
    models = (existing or {}).get("models")
    if not isinstance(models, dict):
        return 0
    try:
        return int(models.get("auto_retries") or 0)
    except (TypeError, ValueError):
        return 0


def _failed_retry_due(existing: dict[str, Any]) -> bool:
    raw = str(existing.get("updated_at") or "")
    if not raw:
        return True
    try:
        stamped = datetime.fromisoformat(raw)
    except ValueError:
        return True
    if stamped.tzinfo is None:
        stamped = stamped.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - stamped >= _FAILED_RETRY_AFTER


def _fresh_failed_window(
    existing: dict[str, Any] | None, input_hash: str, *, force: bool
) -> bool:
    if force or not existing or existing.get("status") != "failed":
        return True
    if input_hash and existing.get("input_hash") != input_hash:
        return True
    return _failed_retry_due(existing)


def _should_skip_failed_retry(
    existing: dict[str, Any] | None, input_hash: str, *, force: bool
) -> bool:
    if force or not existing or existing.get("status") != "failed":
        return False
    if _fresh_failed_window(existing, input_hash, force=force):
        return False
    return _auto_retries(existing) >= _MAX_AUTO_RETRIES


async def run_lead_brief(
    env: Any,
    business_id: str,
    *,
    force: bool = False,
    mode: str = "brief",
    angle_id: str = "",
) -> dict[str, Any]:
    """Generate or refresh a brief, or write a pitch onto the current brief."""
    inputs = await _load_inputs(env, business_id)
    db = inputs["db"]
    briefs = LeadBriefsRepo(db)
    businesses = BusinessesRepo(db)
    mod = _lead_brief_mod()

    if mode == "pitch":
        return await _run_pitch(
            env, briefs, inputs, mod, angle_id=angle_id
        )

    input_hash = _input_hash(mod, inputs)
    existing = await briefs.get_by_business_id(business_id)
    if existing is not None and not existing.get("status"):
        existing = None
    if (
        not force
        and existing
        and existing.get("status") == "ready"
        and input_hash
        and existing.get("input_hash") == input_hash
    ):
        return {"ok": True, "skipped": True, "reason": "unchanged", "brief": existing}

    if _should_skip_failed_retry(existing, input_hash, force=force):
        return {
            "ok": True,
            "skipped": True,
            "reason": "failed_retry_wait",
            "brief": existing,
        }

    token = await briefs.claim_run(business_id)
    if not token:
        return {"ok": True, "skipped": True, "reason": "in_progress", "brief": existing}

    if existing and existing.get("status") == "ready" and (
        force or (input_hash and existing.get("input_hash") != input_hash)
    ):
        await briefs.mark_stale(business_id)

    fresh_window = _fresh_failed_window(existing, input_hash, force=force)
    try:
        generated = await mod.generate_brief(
            env,
            business=inputs["business"],
            research=inputs["research"],
            contacts=inputs["contacts"],
            enrichment=inputs["enrichment"],
            profile=inputs["profile"],
            icp=inputs["icp"],
        )
    except Exception as exc:
        kept = dict(existing or {})
        models = dict(kept.get("models") or {}) if isinstance(kept.get("models"), dict) else {}
        retries = 0 if fresh_window else _auto_retries(existing) + 1
        models["auto_retries"] = retries
        kept["models"] = models
        kept["input_hash"] = input_hash
        await briefs.save_if_current(
            business_id,
            token,
            kept,
            status="failed",
            error=error_text(exc)[:500],
        )
        await _apply_score_if_brief_failed(db, business_id)
        raise

    if not isinstance(generated, dict):
        await briefs.release_run(business_id, token)
        raise ValueError("generate_brief returned no brief")
    generated = dict(generated)
    generated["input_hash"] = generated.get("input_hash") or input_hash
    models = dict(generated.get("models") or {}) if isinstance(generated.get("models"), dict) else {}
    models.pop("auto_retries", None)
    generated["models"] = models
    saved = await briefs.save_if_current(
        business_id, token, generated, status="ready", error=""
    )
    if saved is None:
        current = await briefs.get_by_business_id(business_id)
        return {"ok": True, "skipped": True, "reason": "superseded", "brief": current}

    previous = (inputs["business"].get("lifecycle_status") or "").lower()
    await businesses.set_lifecycle_status(
        business_id, after_brief(previous, str(saved.get("verdict") or ""))
    )
    return {"ok": True, "brief": saved}


async def _run_pitch(
    env: Any,
    briefs: LeadBriefsRepo,
    inputs: dict[str, Any],
    mod: Any,
    *,
    angle_id: str,
) -> dict[str, Any]:
    business_id = inputs["business"]["id"]
    existing = await briefs.get_by_business_id(business_id)
    if not existing or existing.get("status") != "ready":
        raise ValueError("Refresh the analysis before writing a pitch")
    if not angle_id:
        raise ValueError("angle_id required")
    token = await briefs.claim_run(business_id)
    if not token:
        raise ValueError("The analysis is being refreshed. Try again in a minute.")
    try:
        pitch = await mod.generate_pitch(
            env,
            brief=existing,
            angle_id=angle_id,
            business=inputs["business"],
            contacts=inputs["contacts"],
            profile=inputs["profile"],
        )
    except Exception:
        await briefs.release_run(business_id, token)
        raise
    if not isinstance(pitch, dict):
        await briefs.release_run(business_id, token)
        raise ValueError("generate_pitch returned no pitch")
    models = dict(existing.get("models") or {})
    if isinstance(pitch.get("models"), dict):
        models.update(pitch["models"])
    saved = await briefs.save_pitch_if_current(
        business_id, token, pitch, models=models
    )
    if saved is None:
        current = await briefs.get_by_business_id(business_id)
        return {"ok": True, "skipped": True, "reason": "superseded", "brief": current}
    return {"ok": True, "brief": saved}


async def _apply_score_if_brief_failed(db: Database, business_id: str) -> None:
    """Old score may qualify a lead only when the brief model failed."""
    brief = await LeadBriefsRepo(db).get_by_business_id(business_id)
    if not brief or brief.get("status") != "failed":
        return
    business = await BusinessesRepo(db).get(business_id)
    if business is None:
        return
    research = await BusinessResearchRepo(db).get_by_business_id(business_id)
    if (research or {}).get("research_status") == "failed":
        return  # the old score describes a site we can no longer read
    score = await LeadScoresRepo(db).get_by_business_id(business_id)
    qualified = bool(score) and float(score.get("overall_score") or 0) >= QUALIFY_THRESHOLD
    previous = business.get("lifecycle_status") or ""
    await BusinessesRepo(db).set_lifecycle_status(
        business_id, after_analysis(previous, qualified)
    )


async def maybe_run_lead_brief(
    env: Any, business_id: str, *, force: bool = False
) -> None:
    """Best-effort brief after research or analysis. Never raises."""
    try:
        await run_lead_brief(env, business_id, force=force, mode="brief")
    except Exception as exc:  # noqa: BLE001
        log_error("lead_brief_failed", exc, business_id=business_id)
    try:
        await _apply_score_if_brief_failed(Database(env.DB), business_id)
    except Exception as exc:  # noqa: BLE001
        log_error("lead_brief_lifecycle_failed", exc, business_id=business_id)
