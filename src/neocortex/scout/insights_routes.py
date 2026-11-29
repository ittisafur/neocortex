"""HTTP routes for Scout insights (`/api/insights/*`).

Deliberately a NEW file, separate from `neocortex.scout.routes` — that
module owns campaigns/businesses dispatch and may be edited by a parallel
agent. Mirrors `neocortex.knowledge.search_routes` conventions:
`handle(request, env, path, method) -> Response | None`.

Ported from lead-gen `apps/api/src/routes/insights.ts`. Session cookie or
AGENT/SCOUT Bearer is required via `require_operator_auth`.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlparse

from workers import Response

from neocortex.auth.middleware import require_operator_auth
from neocortex.scout.insights import create_insights_service


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


def _query_param(request: Any, name: str) -> str:
    """Return query string value or "" (never None)."""
    url = getattr(request, "url", None)
    raw = url if isinstance(url, str) else str(url) if url is not None else ""
    query = urlparse(raw).query
    values = parse_qs(query).get(name)
    return values[0] if values else ""


_OWNED_GETS = (
    "/api/insights/funnel",
    "/api/insights/segments",
    "/api/insights/angles",
    "/api/insights/costs",
    "/api/insights/digest",
)


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch `/api/insights/*` GETs, or return None for the next module."""
    if method != "GET" or path not in _OWNED_GETS:
        return None

    denied = await require_operator_auth(request, env)
    if denied is not None:
        return denied

    if path == "/api/insights/funnel":
        campaign_id = _query_param(request, "campaignId") or None
        data = await create_insights_service(env).funnel(campaign_id)
        return _json_response(data)

    if path == "/api/insights/segments":
        data = await create_insights_service(env).segments()
        return _json_response(data)

    if path == "/api/insights/angles":
        data = await create_insights_service(env).angles()
        return _json_response(data)

    if path == "/api/insights/costs":
        data = await create_insights_service(env).costs()
        return _json_response(data)

    if path == "/api/insights/digest":
        data = await create_insights_service(env).weekly_digest()
        return _json_response(data)

    return None
