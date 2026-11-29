"""HTTP routes for the LLM package.

The only module in `neocortex.llm` allowed to import `workers.Response` or
know about D1 request wiring (besides `budget.py`'s pure I/O functions) —
see the package docstring in `neocortex.llm.__init__`.
"""

from __future__ import annotations

import json

from workers import Response

from neocortex.auth.middleware import require_operator_auth
from neocortex.db import D1
from neocortex.llm import budget
from neocortex.llm.router import known_providers


async def handle(request, env, path: str, method: str) -> Response | None:
    """Dispatch an LLM route, or return None if this module doesn't own `path`."""
    if path != "/api/llm/budget" or method != "GET":
        return None

    denied = await require_operator_auth(request, env)
    if denied is not None:
        return denied

    return await _handle_budget(env)


async def _handle_budget(env) -> Response:
    db = D1(env.DB)
    usage: dict[str, dict] = {}
    for provider in sorted(known_providers()):
        usage[provider] = await budget.usage_today(db, provider)

    body = {"ok": True, "usage": usage}
    return Response(json.dumps(body), headers={"content-type": "application/json"})
