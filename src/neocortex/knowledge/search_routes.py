"""HTTP routes for semantic search + ICP generation (Atlas Phase 2).

Deliberately a NEW file, separate from `neocortex.knowledge.routes` (the
existing CRUD routes for this vertical) — see that module's docstring,
which explicitly carves out `POST /api/knowledge/search` and
`POST /api/icps/generate` as not its concern. Keeping these on their own
file lets this piece of work land without touching a file another agent
might be editing concurrently.

Mirrors the route-module conventions in `neocortex.knowledge.routes`:
`handle(request, env, path, method) -> Response | None`, `_json_response`/
`_read_json_body` copied verbatim from the same source they were copied
from there (`neocortex.auth.routes`).
"""

from __future__ import annotations

import json
from typing import Any

from workers import Response

from neocortex.auth.middleware import require_operator_auth
from neocortex.knowledge.icp_generation import generate_icp
from neocortex.knowledge.search import search_knowledge


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


async def _read_json_body(request: Any) -> dict[str, Any]:
    """Parse a JSON request body, tolerant of either Request API shape.

    Copied from `neocortex.knowledge.routes._read_json_body` (itself copied
    from `neocortex.auth.routes._read_json_body`).
    """
    json_method = getattr(request, "json", None)
    if callable(json_method):
        return await json_method()
    return json.loads(await request.text())


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch `POST /api/knowledge/search` and `POST /api/icps/generate`,
    or return None so `src/entry.py`'s dispatch loop can try the next
    module / fall through to 404 or ASSETS."""
    if path == "/api/knowledge/search" and method == "POST":
        denied = await require_operator_auth(request, env)
        if denied is not None:
            return denied
        return await _handle_search(request, env)

    if path == "/api/icps/generate" and method == "POST":
        denied = await require_operator_auth(request, env)
        if denied is not None:
            return denied
        return await _handle_generate_icp(request, env)

    return None


async def _handle_search(request: Any, env: Any) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    profile_id = body.get("profile_id")
    question = body.get("question")
    if not profile_id or not question:
        return _json_response(
            {"ok": False, "error": "profile_id and question required"}, status=400
        )

    top_k = body.get("top_k") or 5
    result = await search_knowledge(env, profile_id, question, top_k=top_k)
    return _json_response({"ok": True, "snippets": result["snippets"], "hits": result["hits"]})


async def _handle_generate_icp(request: Any, env: Any) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    profile_id = body.get("profile_id")
    prompt = body.get("prompt")
    if not profile_id or not prompt:
        return _json_response(
            {"ok": False, "error": "profile_id and prompt required"}, status=400
        )

    title = body.get("title", "")

    try:
        icp = await generate_icp(env, profile_id=profile_id, prompt=prompt, title=title)
    except ValueError as exc:
        message = str(exc)
        if message == "profile not found":
            return _json_response({"ok": False, "error": message}, status=404)
        return _json_response({"ok": False, "error": message}, status=500)
    except Exception as exc:  # noqa: BLE001 — mirror the TS route's catch-all -> 500
        return _json_response({"ok": False, "error": str(exc)}, status=500)

    return _json_response({"ok": True, "icp": icp}, status=201)
