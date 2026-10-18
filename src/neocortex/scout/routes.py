"""HTTP routes for the Scout vertical (campaign-driven lead discovery).

Mirrors the route-module conventions in `neocortex.knowledge.routes`:
`handle(request, env, path, method) -> Response | None`, `_json_response`,
`_read_json_body`, `_query_param` (all copied/adapted from that module —
no shared helper module exists for these yet across domains; flagged to
the integrator as a future dedup opportunity, same category as that
module's own doc comments about convention duplication).

Ported HTTP shapes from `scout-legacy/apps/api/src/routes/{campaigns,
businesses}.ts`, with two deliberate differences:
  1. No `requireAuth` middleware — this phase doesn't wire Scout routes
     through `neocortex.auth` (out of scope; not requested).
  2. No Cloudflare Queues — `POST /api/campaigns/{id}/discover` and
     `POST /api/businesses/{id}/research` both go through the existing
     generic `jobs` + Workflow harness (`DISCOVERY_WORKFLOW`/
     `RESEARCH_WORKFLOW`, reported separately for `src/entry.py`) instead
     of the TS's queue-send-with-inline-fallback.

Validation is hand-rolled (required fields + basic type/range checks), not
Zod — same manual-validation style as `neocortex.knowledge.routes`. Mirrors
`CreateCampaignSchema`/`GeographySchema`/`CampaignFiltersSchema`/
`DiscoverCampaignSchema`/`BusinessListQuerySchema` from
`packages/shared/src/schemas/index.ts` closely enough for this phase's
needs, without pulling in a schema library.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlparse

from workers import Response

from neocortex.db.d1 import D1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.business_sources import BusinessSourcesRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.scout.research import run_campaign_research

# Port of `CampaignFiltersSchema`'s `maxResults` bounds (positive, <= 200).
_MAX_RESULTS_CEILING = 200
# Port of `BusinessListQuerySchema`'s `limit` bounds.
_BUSINESS_LIST_LIMIT_DEFAULT = 50
_BUSINESS_LIST_LIMIT_CEILING = 200


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


async def _read_json_body(request: Any) -> dict[str, Any]:
    """Copied from `neocortex.knowledge.routes._read_json_body` — see that
    module's docstring for why the `getattr` guard exists."""
    json_method = getattr(request, "json", None)
    if callable(json_method):
        return await json_method()
    return json.loads(await request.text())


def _query_param(request: Any, name: str) -> str:
    """Copied from `neocortex.knowledge.routes._query_param` — see that
    module's docstring. Returns "" (never None) if absent."""
    url = getattr(request, "url", None)
    raw = url if isinstance(url, str) else str(url) if url is not None else ""
    query = urlparse(raw).query
    values = parse_qs(query).get(name)
    return values[0] if values else ""


def _int_query_param(request: Any, name: str, default: int) -> int:
    raw = _query_param(request, name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch a `/api/campaigns/*` or `/api/businesses/*` route, or
    return None so `src/entry.py`'s dispatch loop can try the next module.
    """
    if path == "/api/campaigns":
        if method == "GET":
            return await _handle_list_campaigns(env)
        if method == "POST":
            return await _handle_create_campaign(request, env)
        return None

    if path.startswith("/api/campaigns/"):
        rest = path.removeprefix("/api/campaigns/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1 and method == "GET":
            return await _handle_get_campaign(env, parts[0])

        if len(parts) == 2 and parts[1] == "discover" and method == "POST":
            return await _handle_discover_campaign(request, env, parts[0])

        if len(parts) == 2 and parts[1] == "research" and method == "POST":
            return await _handle_campaign_research(env, parts[0])

        return None

    if path == "/api/businesses" and method == "GET":
        return await _handle_list_businesses(request, env)

    if path.startswith("/api/businesses/"):
        rest = path.removeprefix("/api/businesses/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1 and method == "GET":
            return await _handle_get_business(env, parts[0])

        if len(parts) == 2 and parts[1] == "research":
            if method == "GET":
                return await _handle_get_business_research(env, parts[0])
            if method == "POST":
                return await _handle_post_business_research(request, env, parts[0])
            return None

        return None

    return None


async def _handle_list_campaigns(env: Any) -> Response:
    campaigns = CampaignsRepo(D1(env.DB))
    return _json_response({"ok": True, "campaigns": await campaigns.list()})


def _validate_geography(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Port of `GeographySchema`: `country` required (non-empty string),
    `states`/`cities` optional lists defaulting to `[]`."""
    if not isinstance(raw, dict):
        return None, "geography must be an object"
    country = raw.get("country")
    if not country or not isinstance(country, str):
        return None, "geography.country required"
    states = raw.get("states") if raw.get("states") is not None else []
    cities = raw.get("cities") if raw.get("cities") is not None else []
    if not isinstance(states, list) or not isinstance(cities, list):
        return None, "geography.states/cities must be lists"
    return {"country": country, "states": states, "cities": cities}, ""


def _validate_filters(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Port of `CampaignFiltersSchema`'s defaulting behavior:
    `target_decision_makers`/`target_services` default to `[]`,
    `max_results` defaults to `40` and must be a positive int <= 200.
    `company_size_min`/`company_size_max` aren't used anywhere in this
    phase's spec (no caller reads them) so they're accepted-but-ignored if
    present, matching the TS schema's `.optional()` on both.
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return None, "filters must be an object"

    target_decision_makers = raw.get("target_decision_makers")
    if target_decision_makers is None:
        target_decision_makers = []
    target_services = raw.get("target_services")
    if target_services is None:
        target_services = []
    if not isinstance(target_decision_makers, list) or not isinstance(target_services, list):
        return None, "filters.target_decision_makers/target_services must be lists"

    max_results = raw.get("max_results", 40)
    if max_results is None:
        max_results = 40
    if not isinstance(max_results, int) or isinstance(max_results, bool) or not (
        1 <= max_results <= _MAX_RESULTS_CEILING
    ):
        return None, f"filters.max_results must be an int in 1..{_MAX_RESULTS_CEILING}"

    return (
        {
            "target_decision_makers": target_decision_makers,
            "target_services": target_services,
            "max_results": max_results,
        },
        "",
    )


async def _handle_create_campaign(request: Any, env: Any) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    name = body.get("name")
    industry = body.get("industry")

    if not name or not isinstance(name, str) or len(name) > 200:
        return _json_response({"ok": False, "error": "name required (1-200 chars)"}, status=400)
    if not industry or not isinstance(industry, str) or len(industry) > 120:
        return _json_response(
            {"ok": False, "error": "industry required (1-120 chars)"}, status=400
        )

    geography, geo_error = _validate_geography(body.get("geography"))
    if geography is None:
        return _json_response({"ok": False, "error": geo_error}, status=400)

    filters, filters_error = _validate_filters(body.get("filters"))
    if filters is None:
        return _json_response({"ok": False, "error": filters_error}, status=400)

    description = body.get("description") or ""
    if not isinstance(description, str) or len(description) > 2000:
        return _json_response(
            {"ok": False, "error": "description must be a string up to 2000 chars"}, status=400
        )

    campaigns = CampaignsRepo(D1(env.DB))
    created = await campaigns.create(
        name=name,
        description=description,
        industry=industry,
        geography=geography,
        filters=filters,
    )
    return _json_response({"ok": True, "campaign": created}, status=201)


async def _handle_get_campaign(env: Any, campaign_id: str) -> Response:
    campaigns = CampaignsRepo(D1(env.DB))
    campaign = await campaigns.get(campaign_id)
    if campaign is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    stats = await campaigns.get_stats(campaign_id)
    return _json_response({"ok": True, "campaign": campaign, "stats": stats})


async def _handle_discover_campaign(request: Any, env: Any, campaign_id: str) -> Response:
    """`POST /api/campaigns/{id}/discover` — port of the TS route's
    find-active-job-or-create-new-job-and-kick-off-discovery flow, minus
    Queues (see module docstring).

    The "already running?" check queries the generic `jobs` table
    directly via a raw `D1(env.DB).all(...)`-equivalent (`.first`, since
    we only need to know if ANY matching row exists) rather than adding a
    new `JobsRepo` method — this is the one call site in the whole repo
    that needs this exact filter shape, so a trivial inline query is less
    churn than growing `JobsRepo`'s surface for a single caller.
    """
    campaigns = CampaignsRepo(D1(env.DB))
    campaign = await campaigns.get(campaign_id)
    if campaign is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        body = {}
    body = body or {}

    max_results = body.get("max_results")
    if max_results is not None:
        if not isinstance(max_results, int) or isinstance(max_results, bool) or not (
            1 <= max_results <= _MAX_RESULTS_CEILING
        ):
            return _json_response(
                {"ok": False, "error": f"max_results must be an int in 1..{_MAX_RESULTS_CEILING}"},
                status=400,
            )
    else:
        max_results = 0  # "use campaign's own filters.max_results" downstream

    db = D1(env.DB)
    active_job = await db.first(
        """
        SELECT * FROM jobs
        WHERE entity_type = 'campaign' AND entity_id = ? AND type = 'discover_campaign'
          AND status IN ('queued', 'running')
        ORDER BY created_at DESC LIMIT 1
        """,
        campaign_id,
    )
    if active_job is not None:
        payload_json = active_job.pop("payload_json", "{}")
        active_job["payload"] = json.loads(payload_json) if payload_json else {}
        return _json_response(
            {"ok": True, "job": active_job, "message": "discovery already in progress"},
            status=202,
        )

    if not hasattr(env, "DISCOVERY_WORKFLOW"):
        return _json_response({"ok": False, "error": "DISCOVERY_WORKFLOW binding missing"}, status=503)

    jobs = JobsRepo(db)
    job_id = await jobs.create(
        type="discover_campaign",
        entity_type="campaign",
        entity_id=campaign_id,
        payload={"campaign_id": campaign_id, "max_results": max_results},
    )

    # UNVERIFIED BINDING CALL SHAPE: same category as `KNOWLEDGE_INDEX_WORKFLOW
    # .create({"params": {...}})` in `neocortex.knowledge.routes` — no
    # independent in-repo confirmation of this exact `.create()` params
    # shape beyond that one call site. Flagged for live-deploy
    # verification.
    instance = await env.DISCOVERY_WORKFLOW.create(
        {"params": {"campaign_id": campaign_id, "job_id": job_id, "max_results": max_results}}
    )
    instance_id = str(getattr(instance, "id", instance))
    await jobs.set_workflow_instance(job_id, instance_id)
    await jobs.update_status(job_id, "running")

    job = await jobs.get(job_id)
    return _json_response({"ok": True, "job": job}, status=202)


async def _handle_campaign_research(env: Any, campaign_id: str) -> Response:
    """`POST /api/campaigns/{id}/research` — no Workflow needed: this is a
    best-effort fan-out loop over `run_business_research` (which already
    owns its own per-business error handling), called inline exactly like
    `enqueueForCampaign` was itself already a plain loop in the TS, not a
    queued job.
    """
    campaigns = CampaignsRepo(D1(env.DB))
    campaign = await campaigns.get(campaign_id)
    if campaign is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    result = await run_campaign_research(env, campaign_id)
    return _json_response({"ok": True, **result}, status=202)


async def _handle_list_businesses(request: Any, env: Any) -> Response:
    campaign_id = _query_param(request, "campaign_id")
    industry = _query_param(request, "industry")
    country = _query_param(request, "country")
    state = _query_param(request, "state")
    q = _query_param(request, "q")

    limit = _int_query_param(request, "limit", _BUSINESS_LIST_LIMIT_DEFAULT)
    offset = _int_query_param(request, "offset", 0)
    limit = max(1, min(limit, _BUSINESS_LIST_LIMIT_CEILING))
    offset = max(0, offset)

    businesses = BusinessesRepo(D1(env.DB))
    result = await businesses.list(
        campaign_id=campaign_id,
        industry=industry,
        country=country,
        state=state,
        q=q,
        limit=limit,
        offset=offset,
    )
    return _json_response({"ok": True, **result})


async def _handle_get_business(env: Any, business_id: str) -> Response:
    businesses = BusinessesRepo(D1(env.DB))
    business = await businesses.get(business_id)
    if business is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    sources = BusinessSourcesRepo(D1(env.DB))
    return _json_response(
        {"ok": True, "business": business, "sources": await sources.list_for_business(business_id)}
    )


async def _handle_get_business_research(env: Any, business_id: str) -> Response:
    businesses = BusinessesRepo(D1(env.DB))
    business = await businesses.get(business_id)
    if business is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    research_repo = BusinessResearchRepo(D1(env.DB))
    research = await research_repo.get_by_business_id(business_id)
    return _json_response({"ok": True, "research": research})


async def _handle_post_business_research(request: Any, env: Any, business_id: str) -> Response:
    """`POST /api/businesses/{id}/research` — routed through the generic
    `jobs` + `RESEARCH_WORKFLOW` harness (same pattern as
    `_handle_discover_campaign`), chosen over an inline direct call for
    consistency with that route and so a single business's research is
    pollable via `GET /api/jobs/{id}` the same way a campaign discovery
    run is. `run_business_research` itself already has its own internal
    try/except for the website-fetch step, so this choice is about
    pollability/consistency, not error-safety — the inline alternative the
    spec also allows would have been equally correct.
    """
    businesses = BusinessesRepo(D1(env.DB))
    business = await businesses.get(business_id)
    if business is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        body = {}
    body = body or {}
    force = bool(body.get("force", False))

    if not hasattr(env, "RESEARCH_WORKFLOW"):
        return _json_response({"ok": False, "error": "RESEARCH_WORKFLOW binding missing"}, status=503)

    db = D1(env.DB)
    jobs = JobsRepo(db)
    job_id = await jobs.create(
        type="research_business",
        entity_type="business",
        entity_id=business_id,
        payload={"business_id": business_id, "force": force},
    )

    instance = await env.RESEARCH_WORKFLOW.create(
        {"params": {"business_id": business_id, "force": force}}
    )
    instance_id = str(getattr(instance, "id", instance))
    await jobs.set_workflow_instance(job_id, instance_id)
    await jobs.update_status(job_id, "running")

    job = await jobs.get(job_id)
    return _json_response({"ok": True, "job": job}, status=202)
