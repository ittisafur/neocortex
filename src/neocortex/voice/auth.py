"""Bearer auth for LiveKit agent → Worker `/internal/*` calls."""

from __future__ import annotations

import json
from typing import Any

from workers import Response


def require_agent_auth(request: Any, env: Any) -> Response | None:
    """Return a 401 Response when `Authorization` is not Bearer AGENT_API_TOKEN.

    Mirrors sales-agent `requireAgentAuth`. Token is read via
    `getattr(env, "AGENT_API_TOKEN", "")` so missing secrets fail closed.
    """
    token = getattr(env, "AGENT_API_TOKEN", "") or ""
    headers = getattr(request, "headers", None)
    if headers is None:
        header = ""
    elif hasattr(headers, "get"):
        header = headers.get("authorization") or headers.get("Authorization") or ""
    else:
        header = ""
    if not token or header != f"Bearer {token}":
        return Response(
            json.dumps({"detail": "unauthorized"}),
            status=401,
            headers={"content-type": "application/json"},
        )
    return None
