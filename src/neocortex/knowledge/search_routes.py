"""HTTP routes for semantic search + ICP generation (Atlas Phase 2).

Deliberately a NEW file, separate from `neocortex.knowledge.routes` (the
existing CRUD routes for this vertical) — see that module's docstring,
which explicitly carves out `POST /api/knowledge/search` and
`POST /api/icps/generate` as not its concern. Keeping these on their own
file lets this piece of work land without touching a file another agent
might be editing concurrently.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.exc import DBAPIError
from starlette.responses import Response

from neocortex.api.deps import get_env, json_body, require_operator
from neocortex.api.errors import ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.knowledge.errors import error_text
from neocortex.knowledge.icp_generation import generate_icp
from neocortex.knowledge.schemas import GenerateIcpBody, SearchBody
from neocortex.knowledge.search import search_knowledge

router = domain_router(
    errors=ErrorStyle(shape="ok_error"),
    auth=require_operator,
)


@router.post("/api/knowledge/search")
async def search(
    request: Request,
    body: SearchBody = json_body(SearchBody),
) -> Response:
    top_k = body.top_k or 5
    result = await search_knowledge(
        get_env(request), body.profile_id, body.question, top_k=top_k
    )
    return json_response(
        {"ok": True, "snippets": result["snippets"], "hits": result["hits"]}
    )


@router.post("/api/icps/generate")
async def generate(
    request: Request,
    body: GenerateIcpBody = json_body(GenerateIcpBody),
) -> Response:
    title = body.title if "title" in body.model_fields_set else ""

    try:
        icp = await generate_icp(
            get_env(request),
            profile_id=body.profile_id,
            prompt=body.prompt,
            title=title,
        )
    except ValueError as exc:
        message = str(exc)
        if message == "profile not found":
            return json_response({"ok": False, "error": message}, status=404)
        return json_response({"ok": False, "error": message}, status=500)
    except Exception as exc:  # noqa: BLE001 — mirror the TS route's catch-all -> 500
        return json_response({"ok": False, "error": error_text(exc)}, status=500)

    return json_response({"ok": True, "icp": icp}, status=201)
