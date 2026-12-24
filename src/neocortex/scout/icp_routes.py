"""HTTP route for creating a Scout campaign from a local Atlas ICP.

Replaces lead-gen `POST /atlas/icps/import` (HTTP Atlas client) with
`POST /api/campaigns/from-icp` against the same-Worker D1 `icps` table.
Registered before scout.routes so this path wins over `/api/campaigns/{id}`.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import get_db, get_env, json_body, require_operator, session_user
from neocortex.api.errors import ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.scout.icp_import import create_campaign_from_icp
from neocortex.scout.schemas import INDUSTRIES_ERROR, IcpImportBody, clean_industries

router = domain_router(
    errors=ErrorStyle(shape="ok_error"),
    auth=require_operator,
)


@router.post("/api/campaigns/from-icp")
async def create_from_icp(
    request: Request,
    db: Any = Depends(get_db),
    user: dict | None = Depends(session_user),
    body: IcpImportBody = json_body(IcpImportBody),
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

    overrides: dict[str, Any] = {
        "allow_draft": bool(body.allow_draft),
        "created_by_user_id": user["id"] if user else "",
    }
    if body.name is not None:
        overrides["name"] = body.name.strip()
    if body.industries_given:
        niches = clean_industries(body.industries)
        if niches is None:
            return json_response(
                {"ok": False, "error": INDUSTRIES_ERROR},
                status=400,
            )
        overrides["industries"] = niches
    else:
        industry = body.industry
        if industry is not None:
            if not isinstance(industry, str) or not 1 <= len(industry.strip()) <= 120:
                return json_response(
                    {"ok": False, "error": "industry must be a non-empty string (1-120 chars)"},
                    status=400,
                )
            overrides["industry"] = industry.strip()

    try:
        campaign = await create_campaign_from_icp(get_env(request), body.icp_id, **overrides)
    except ValueError as exc:
        return json_response({"ok": False, "error": str(exc)}, status=400)

    return json_response({"ok": True, "campaign": campaign}, status=201)
