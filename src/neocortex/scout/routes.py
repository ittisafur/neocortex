"""HTTP routes for the Scout vertical (campaign-driven lead discovery).

Ported HTTP shapes from `scout-legacy/apps/api/src/routes/{campaigns,
businesses}.ts`, with two deliberate differences:
  1. Session cookie or AGENT/SCOUT Bearer is required via operator auth.
  2. No Cloudflare Queues — discover/research go through the generic
     `jobs` + Workflow harness.

Insights live in `neocortex.scout.insights_routes`. ICP import lives in
`neocortex.scout.icp_routes` and is registered first so
`POST /api/campaigns/from-icp` wins over `/api/campaigns/{id}`.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import (
    get_db,
    get_env,
    json_body,
    query_model,
    require_operator,
    session_user,
    viewer_scope,
)
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT, is_demo, is_staff
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.business_sources import BusinessSourcesRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.lead_briefs import LeadBriefsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.scout.handoff import handoff_to_voice
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD
from neocortex.scout.research import run_campaign_research
from neocortex.scout.schemas import (
    BusinessListQuery,
    CampaignListQuery,
    CreateCampaignBody,
    DiscoverCampaignBody,
    DossierBody,
    ForceBody,
    HandoffBody,
    PitchBody,
    store_campaign_niches,
)

# Port of `BusinessListQuerySchema`'s `limit` bounds.
_BUSINESS_LIST_LIMIT_CEILING = 200

_SCOUT_ERRORS = ErrorStyle(shape="ok_error")
_EMPTY_BODY = ErrorStyle(shape="ok_error", invalid_json_as_empty=True)

router = domain_router(errors=_SCOUT_ERRORS, auth=require_operator)


def _not_found() -> ApiError:
    return ApiError(404, {"ok": False, "error": "not found"})


async def load_campaign(
    campaign_id: str,
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
) -> dict[str, Any]:
    user_id, unrestricted = scope
    campaign = await CampaignsRepo(db).accessible(
        campaign_id, user_id=user_id, unrestricted=unrestricted
    )
    if campaign is None:
        raise _not_found()
    return campaign


async def load_business(
    business_id: str,
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
) -> dict[str, Any]:
    user_id, unrestricted = scope
    business = await BusinessesRepo(db).accessible(
        business_id, user_id=user_id, unrestricted=unrestricted
    )
    if business is None:
        raise _not_found()
    return business


@router.get("/api/campaigns")
async def list_campaigns(
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
    query: CampaignListQuery = query_model(CampaignListQuery),
) -> Response:
    user_id, unrestricted = scope
    limit = max(1, min(query.limit, _BUSINESS_LIST_LIMIT_CEILING))
    owner = None if unrestricted else user_id
    return json_response(
        {
            "ok": True,
            "campaigns": await CampaignsRepo(db).list(
                limit=limit, created_by_user_id=owner
            ),
        }
    )


@router.post("/api/campaigns")
async def create_campaign(
    db: Any = Depends(get_db),
    user: dict | None = Depends(session_user),
    body: CreateCampaignBody = json_body(CreateCampaignBody),
) -> Response:
    campaigns = CampaignsRepo(db)
    if await campaigns.demo_daily_limit_reached(user):
        return json_response(
            {
                "ok": False,
                "error": "demo_campaign_limit",
                "limit": DEMO_CAMPAIGN_DAILY_LIMIT,
            },
            status=429,
        )

    industry, filters = store_campaign_niches(
        body.industries_parsed or [body.industry],
        body.filters_parsed or {},
    )
    created = await campaigns.create(
        name=body.name,
        description=body.description_parsed,
        industry=industry,
        geography=body.geography_parsed or {},
        filters=filters,
        created_by_user_id=user["id"] if user else "",
    )
    return json_response({"ok": True, "campaign": created}, status=201)


@router.get("/api/campaigns/{campaign_id}")
async def get_campaign(
    campaign: dict = Depends(load_campaign),
    db: Any = Depends(get_db),
) -> Response:
    stats = await CampaignsRepo(db).get_stats(campaign["id"])
    return json_response({"ok": True, "campaign": campaign, "stats": stats})


@router.post("/api/campaigns/{campaign_id}/discover")
async def discover_campaign(
    request: Request,
    campaign: dict = Depends(load_campaign),
    db: Any = Depends(get_db),
    body: DiscoverCampaignBody = json_body(DiscoverCampaignBody, style=_EMPTY_BODY),
) -> Response:
    """`POST /api/campaigns/{id}/discover` — find-active-job or create a job
    and kick off discovery. No Queues (see module docstring).
    """
    campaign_id = campaign["id"]
    max_results = body.max_results_resolved
    jobs = JobsRepo(db)
    active_job = await jobs.find_active(
        type="discover_campaign", entity_type="campaign", entity_id=campaign_id
    )
    if active_job is not None:
        return json_response(
            {"ok": True, "job": active_job, "message": "discovery already in progress"},
            status=202,
        )

    env = get_env(request)
    if not hasattr(env, "DISCOVERY_WORKFLOW"):
        return json_response(
            {"ok": False, "error": "DISCOVERY_WORKFLOW binding missing"}, status=503
        )

    job_id = await jobs.create(
        type="discover_campaign",
        entity_type="campaign",
        entity_id=campaign_id,
        payload={"campaign_id": campaign_id, "max_results": max_results},
    )
    await jobs.start_workflow(
        job_id,
        env.DISCOVERY_WORKFLOW,
        {"campaign_id": campaign_id, "max_results": max_results},
    )
    job = await jobs.get(job_id)
    return json_response({"ok": True, "job": job}, status=202)


@router.post("/api/campaigns/{campaign_id}/research")
async def campaign_research(
    request: Request,
    campaign: dict = Depends(load_campaign),
) -> Response:
    """`POST /api/campaigns/{id}/research` — inline fan-out, no Workflow."""
    result = await run_campaign_research(get_env(request), campaign["id"])
    return json_response({"ok": True, **result}, status=202)


@router.get("/api/businesses")
async def list_businesses(
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
    query: BusinessListQuery = query_model(BusinessListQuery),
) -> Response:
    user_id, unrestricted = scope
    campaign_id = query.campaign_id
    limit = max(1, min(query.limit, _BUSINESS_LIST_LIMIT_CEILING))
    offset = max(0, query.offset)

    if campaign_id and not unrestricted:
        campaign = await CampaignsRepo(db).accessible(
            campaign_id, user_id=user_id, unrestricted=False
        )
        if campaign is None:
            return json_response({"ok": True, "items": [], "total": 0})

    result = await BusinessesRepo(db).list(
        campaign_id=campaign_id,
        industry=query.industry,
        country=query.country,
        state=query.state,
        q=query.q,
        owner_user_id=None if unrestricted else user_id,
        limit=limit,
        offset=offset,
        verdict=query.verdict_parsed,
        service=query.service_parsed,
        has_website=query.has_website_parsed,
        has_phone=query.has_phone_parsed,
        has_email=query.has_email_parsed,
        claimed=query.claimed_parsed,
        rating_min=query.rating_min_parsed,
        rating_max=query.rating_max_parsed,
        reviews_min=query.reviews_min_parsed,
        reviews_max=query.reviews_max_parsed,
        photos_min=query.photos_min_parsed,
        photos_max=query.photos_max_parsed,
        score_min=query.score_min_parsed,
        score_max=query.score_max_parsed,
    )
    return json_response({"ok": True, **result})


@router.get("/api/businesses/facets")
async def business_facets(
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
) -> Response:
    """Distinct stored countries and states (per country) with counts."""
    user_id, unrestricted = scope
    if not unrestricted and not user_id:
        return json_response({"ok": True, "countries": [], "states": {}})
    facets = await BusinessesRepo(db).facets(
        owner_user_id=None if unrestricted else user_id
    )
    return json_response({"ok": True, **facets})


@router.get("/api/businesses/{business_id}")
async def get_business(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    sources = BusinessSourcesRepo(db)
    return json_response(
        {
            "ok": True,
            "business": business,
            "sources": await sources.list_for_business(business["id"]),
        }
    )


@router.get("/api/businesses/{business_id}/research")
async def get_business_research(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    research = await BusinessResearchRepo(db).get_by_business_id(business["id"])
    return json_response({"ok": True, "research": research})


@router.post("/api/businesses/{business_id}/research")
async def post_business_research(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    body: ForceBody = json_body(ForceBody, style=_EMPTY_BODY),
) -> Response:
    business_id = business["id"]
    force = body.force_flag
    env = get_env(request)
    if not hasattr(env, "RESEARCH_WORKFLOW"):
        return json_response(
            {"ok": False, "error": "RESEARCH_WORKFLOW binding missing"}, status=503
        )

    jobs = JobsRepo(db)
    job_id = await jobs.create(
        type="research_business",
        entity_type="business",
        entity_id=business_id,
        payload={"business_id": business_id, "force": force},
    )
    await jobs.start_workflow(
        job_id, env.RESEARCH_WORKFLOW, {"business_id": business_id, "force": force}
    )
    job = await jobs.get(job_id)
    return json_response({"ok": True, "job": job}, status=202)


async def _start_business_workflow(
    request: Request,
    db: Any,
    *,
    business_id: str,
    job_type: str,
    binding_attr: str,
    force: bool,
    extra_params: dict[str, Any] | None = None,
) -> Response:
    env = get_env(request)
    if not hasattr(env, binding_attr):
        return json_response(
            {"ok": False, "error": f"{binding_attr} binding missing"}, status=503
        )

    jobs = JobsRepo(db)
    payload = {"business_id": business_id, "force": force}
    if extra_params:
        payload.update(extra_params)
    job_id = await jobs.create(
        type=job_type,
        entity_type="business",
        entity_id=business_id,
        payload=payload,
    )
    await jobs.start_workflow(job_id, getattr(env, binding_attr), payload)
    job = await jobs.get(job_id)
    return json_response({"ok": True, "job": job}, status=202)


@router.post("/api/businesses/{business_id}/analyze")
async def post_business_analyze(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    body: ForceBody = json_body(ForceBody, style=_EMPTY_BODY),
) -> Response:
    return await _start_business_workflow(
        request,
        db,
        business_id=business["id"],
        job_type="analyze_business",
        binding_attr="ANALYZE_WORKFLOW",
        force=body.force_flag,
    )


@router.post("/api/businesses/{business_id}/enrich")
async def post_business_enrich(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    body: ForceBody = json_body(ForceBody, style=_EMPTY_BODY),
) -> Response:
    business_id = business["id"]
    if not business.get("domain") and not business.get("website_url"):
        return json_response(
            {"ok": False, "error": "Business has no domain/website for enrichment"},
            status=400,
        )
    force = body.force_flag

    if not force:
        existing = await BusinessEnrichmentRepo(db).get_by_business_id(business_id)
        if existing and existing.get("enrich_status") == "completed" and existing.get(
            "enriched_at"
        ):
            from neocortex.scout.enrichment_service import _is_fresh

            if _is_fresh(existing):
                contacts = await ContactsRepo(db).list_for_business(business_id)
                return json_response(
                    {
                        "ok": True,
                        "skipped": True,
                        "reason": "fresh_cache",
                        "enrichment": existing,
                        "contacts": contacts,
                    }
                )

    return await _start_business_workflow(
        request,
        db,
        business_id=business_id,
        job_type="enrich_business",
        binding_attr="ENRICH_WORKFLOW",
        force=force,
    )


@router.get("/api/businesses/{business_id}/enrich")
async def get_business_enrich(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    enrichment = await BusinessEnrichmentRepo(db).get_by_business_id(business["id"])
    return json_response({"ok": True, "enrichment": enrichment})


@router.get("/api/businesses/{business_id}/enrichment")
async def get_business_enrichment(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    enrichment = await BusinessEnrichmentRepo(db).get_by_business_id(business["id"])
    return json_response({"ok": True, "enrichment": enrichment})


@router.get("/api/businesses/{business_id}/contacts")
async def get_business_contacts(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    enrichment = await BusinessEnrichmentRepo(db).get_by_business_id(business["id"])
    contacts = await ContactsRepo(db).list_for_business(business["id"])
    return json_response({"ok": True, "enrichment": enrichment, "contacts": contacts})


def _demo_cannot_spend(user: dict | None) -> Response | None:
    if user and is_demo(user.get("role")):
        return json_response({"ok": False, "error": "demo_forbidden"}, status=403)
    return None


@router.get("/api/businesses/{business_id}/brief")
async def get_business_brief(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    brief = await LeadBriefsRepo(db).get_by_business_id(business["id"])
    if brief is not None and not brief.get("status"):
        brief = None
    return json_response({"ok": True, "brief": brief})


@router.post("/api/businesses/{business_id}/brief")
async def post_business_brief(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    user: dict | None = Depends(session_user),
    body: ForceBody = json_body(ForceBody, style=_EMPTY_BODY),
) -> Response:
    denied = _demo_cannot_spend(user)
    if denied is not None:
        return denied
    jobs = JobsRepo(db)
    active_job = await jobs.find_active(
        type="lead_brief", entity_type="business", entity_id=business["id"]
    )
    if active_job is not None:
        return json_response(
            {"ok": True, "job": active_job, "message": "brief already in progress"},
            status=202,
        )
    if await jobs.find_active(type="lead_pitch", entity_type="business", entity_id=business["id"]):
        return json_response({"error": "A pitch is being written. Try again in a minute."}, status=409)
    return await _start_business_workflow(
        request,
        db,
        business_id=business["id"],
        job_type="lead_brief",
        binding_attr="LEAD_BRIEF",
        force=body.force_flag,
        extra_params={"mode": "brief", "angle_id": ""},
    )


@router.post("/api/businesses/{business_id}/pitch")
async def post_business_pitch(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    user: dict | None = Depends(session_user),
    body: PitchBody = json_body(PitchBody, style=_EMPTY_BODY),
) -> Response:
    denied = _demo_cannot_spend(user)
    if denied is not None:
        return denied
    jobs = JobsRepo(db)
    active_job = await jobs.find_active(
        type="lead_pitch", entity_type="business", entity_id=business["id"]
    )
    if active_job is not None:
        return json_response(
            {"ok": True, "job": active_job, "message": "pitch already in progress"},
            status=202,
        )
    if await jobs.find_active(type="lead_brief", entity_type="business", entity_id=business["id"]):
        return json_response({"error": "The analysis is being refreshed. Try again in a minute."}, status=409)
    return await _start_business_workflow(
        request,
        db,
        business_id=business["id"],
        job_type="lead_pitch",
        binding_attr="LEAD_BRIEF",
        force=False,
        extra_params={"mode": "pitch", "angle_id": body.angle_id_str},
    )


@router.get("/api/businesses/{business_id}/dossier")
async def get_business_dossier(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    business_id = business["id"]
    dossier = await LeadDossiersRepo(db).get_by_business_id(business_id)
    score = await LeadScoresRepo(db).get_by_business_id(business_id)
    if (
        dossier
        and dossier.get("status") == "ready"
        and score is not None
        and float(score.get("overall_score") or 0) < QUALIFY_THRESHOLD
    ):
        scored_at = str(score.get("scored_at") or "")
        note_at = str(dossier.get("updated_at") or "")
        # A note forced after the latest score stays current; GET never writes.
        if not (scored_at and note_at and note_at >= scored_at):
            dossier = {**dossier, "status": "stale"}
    return json_response({"ok": True, "dossier": dossier})


@router.post("/api/businesses/{business_id}/dossier")
async def post_business_dossier(
    request: Request,
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
    body: DossierBody = json_body(DossierBody, style=_EMPTY_BODY),
) -> Response:
    business_id = business["id"]
    force = body.force_flag
    campaign_id = body.campaign_id_str

    if not force:
        existing = await LeadDossiersRepo(db).get_by_business_id(business_id)
        score = await LeadScoresRepo(db).get_by_business_id(business_id)
        rejected = score is not None and float(score.get("overall_score") or 0) < QUALIFY_THRESHOLD
        scored_at = str((score or {}).get("scored_at") or "")
        note_at = str((existing or {}).get("updated_at") or "")
        current = bool(existing and existing.get("status") == "ready")
        if current and not rejected and (not scored_at or note_at >= scored_at):
            return json_response({"ok": True, "skipped": True, "dossier": existing})

    return await _start_business_workflow(
        request,
        db,
        business_id=business_id,
        job_type="generate_dossier",
        binding_attr="DOSSIER_WORKFLOW",
        force=force,
        extra_params={"campaign_id": campaign_id},
    )


@router.get("/api/businesses/{business_id}/score")
async def get_business_score(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    score = await LeadScoresRepo(db).get_by_business_id(business["id"])
    return json_response({"ok": True, "score": score})


@router.get("/api/businesses/{business_id}/opportunities")
async def get_business_opportunities(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    items = await OpportunitiesRepo(db).list_for_business(business["id"])
    return json_response({"ok": True, "opportunities": items})


@router.get("/api/businesses/{business_id}/pain-points")
async def get_business_pain_points(
    business: dict = Depends(load_business),
    db: Any = Depends(get_db),
) -> Response:
    items = await PainPointsRepo(db).list_for_business(business["id"])
    return json_response({"ok": True, "pain_points": items})


@router.post("/api/businesses/{business_id}/handoff")
async def post_business_handoff(
    request: Request,
    business: dict = Depends(load_business),
    body: HandoffBody = json_body(HandoffBody, style=_EMPTY_BODY),
    user: dict | None = Depends(session_user),
) -> Response:
    """Direct `call_tasks` insert via `handoff_to_voice`."""
    try:
        result = await handoff_to_voice(
            get_env(request),
            business_id=business["id"],
            dossier_id=str(body.dossier_id or ""),
            campaign_id=str(body.campaign_id or ""),
            company_profile_id=str(body.company_profile_id or ""),
            phone=str(body.phone or ""),
            lead_name=str(body.lead_name or ""),
            company_name=str(body.company_name or ""),
            call_opener=str(body.call_opener or ""),
            messaging_angle=str(body.messaging_angle or ""),
            pain_points=body.pain_points,
            qualification_questions=body.qualification_questions,
            consent_ref=str(body.consent_ref or ""),
            staff_call=is_staff(user),
        )
    except ValueError as exc:
        return json_response({"ok": False, "error": str(exc)}, status=400)

    return json_response(result, status=201)
