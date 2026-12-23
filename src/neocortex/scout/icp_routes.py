"""HTTP route for creating a Scout campaign from a local Atlas ICP.

Deliberately a NEW file, separate from `neocortex.scout.routes` — that
module owns campaigns/businesses dispatch and may be edited by a parallel
agent. Mirrors `neocortex.scout.insights_routes` conventions:
`handle(request, env, path, method) -> Response | None`.

Replaces lead-gen `POST /atlas/icps/import` (HTTP Atlas client) with
`POST /api/campaigns/from-icp` against the same-Worker D1 `icps` table.
"""

from __future__ import annotations

import json
from typing import Any

from workers import Response

from neocortex.auth.middleware import require_session_user
from neocortex.auth.roles import DEMO_CAMPAIGN_DAILY_LIMIT
from neocortex.db.d1 import D1
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.scout.icp_import import create_campaign_from_icp


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


async def _read_json_body(request: Any) -> dict[str, Any]:
    json_method = getattr(request, "json", None)
    if callable(json_method):
        return await json_method()
    return json.loads(await request.text())


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch `POST /api/campaigns/from-icp`, or return None for the next module."""
    if path != "/api/campaigns/from-icp" or method != "POST":
        return None

    user, session_err = await require_session_user(request, env)
    if session_err is not None:
        return session_err

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    icp_id = body.get("icp_id")
    if not icp_id or not isinstance(icp_id, str):
        return _json_response({"ok": False, "error": "icp_id required"}, status=400)

    name = body.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip() or len(name) > 200):
        return _json_response(
            {"ok": False, "error": "name must be a non-empty string (1-200 chars)"},
            status=400,
        )

    campaigns = CampaignsRepo(D1(env.DB))
    if await campaigns.demo_daily_limit_reached(user):
        return _json_response(
            {
                "ok": False,
                "error": "demo_campaign_limit",
                "limit": DEMO_CAMPAIGN_DAILY_LIMIT,
            },
            status=429,
        )

    overrides: dict[str, Any] = {
        "allow_draft": bool(body.get("allow_draft", False)),
        "created_by_user_id": user["id"] if user else "",
    }
    if name is not None:
        overrides["name"] = name.strip()
    industry = body.get("industry")
    if industry is not None:
        if not isinstance(industry, str) or not 1 <= len(industry.strip()) <= 120:
            return _json_response(
                {"ok": False, "error": "industry must be a non-empty string (1-120 chars)"},
                status=400,
            )
        overrides["industry"] = industry.strip()

    try:
        campaign = await create_campaign_from_icp(env, icp_id, **overrides)
    except ValueError as exc:
        return _json_response({"ok": False, "error": str(exc)}, status=400)

    return _json_response({"ok": True, "campaign": campaign}, status=201)
