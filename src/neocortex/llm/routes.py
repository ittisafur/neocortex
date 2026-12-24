"""HTTP routes for the LLM package."""

from __future__ import annotations

from fastapi import Request
from starlette.responses import Response

from neocortex.api.deps import get_env, require_operator
from neocortex.api.errors import domain_router
from neocortex.api.responses import json_response
from neocortex.db.session import Database
from neocortex.llm import budget
from neocortex.llm.router import known_providers

router = domain_router(auth=require_operator)


@router.get("/api/llm/budget")
async def budget_today(request: Request) -> Response:
    db = Database(get_env(request).DB)
    usage = await budget.usage_today_for(db, sorted(known_providers()))
    return json_response({"ok": True, "usage": usage})
