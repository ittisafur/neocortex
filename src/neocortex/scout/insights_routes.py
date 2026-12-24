"""HTTP routes for Scout insights (`/api/insights/*`).

Deliberately a NEW file, separate from `neocortex.scout.routes` — that
module owns campaigns/businesses dispatch and may be edited by a parallel
agent. Session cookie or AGENT/SCOUT Bearer is required via operator auth.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import (
    get_db,
    get_env,
    query_param,
    require_operator,
    viewer_scope,
)
from neocortex.api.errors import ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.scout.insights import create_insights_service

router = domain_router(
    errors=ErrorStyle(shape="ok_error"),
    auth=require_operator,
)


def _owner_user_id(scope: tuple) -> str | None:
    user_id, unrestricted = scope
    return None if unrestricted else user_id


@router.get("/api/insights/funnel")
async def insights_funnel(
    request: Request,
    db: Any = Depends(get_db),
    scope: tuple = Depends(viewer_scope),
) -> Response:
    user_id, unrestricted = scope
    campaign_id = query_param(request, "campaignId") or None
    if campaign_id and not unrestricted:
        campaign = await CampaignsRepo(db).accessible(
            campaign_id, user_id=user_id, unrestricted=False
        )
        if campaign is None:
            return json_response(
                {"lifecycle": [], "handoffs": [], "campaignId": campaign_id}
            )
    svc = create_insights_service(get_env(request))
    return json_response(
        await svc.funnel(campaign_id, owner_user_id=_owner_user_id(scope))
    )


@router.get("/api/insights/segments")
async def insights_segments(
    request: Request, scope: tuple = Depends(viewer_scope)
) -> Response:
    svc = create_insights_service(get_env(request))
    return json_response(await svc.segments(owner_user_id=_owner_user_id(scope)))


@router.get("/api/insights/angles")
async def insights_angles(
    request: Request, scope: tuple = Depends(viewer_scope)
) -> Response:
    svc = create_insights_service(get_env(request))
    return json_response(await svc.angles(owner_user_id=_owner_user_id(scope)))


@router.get("/api/insights/costs")
async def insights_costs(
    request: Request, scope: tuple = Depends(viewer_scope)
) -> Response:
    svc = create_insights_service(get_env(request))
    return json_response(await svc.costs(owner_user_id=_owner_user_id(scope)))


@router.get("/api/insights/digest")
async def insights_digest(
    request: Request, scope: tuple = Depends(viewer_scope)
) -> Response:
    svc = create_insights_service(get_env(request))
    return json_response(await svc.weekly_digest(owner_user_id=_owner_user_id(scope)))
