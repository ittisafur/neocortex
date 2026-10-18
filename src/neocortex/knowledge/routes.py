"""HTTP routes for the `company knowledge` vertical (Atlas Phase 1).

This module owns only plain CRUD surfaces for `company_profiles` and
`knowledge_documents`/`icps` — see the repo classes in
`neocortex.db.repos.{profiles,documents,chunks,icps}` for the underlying data
access. Upload/ingestion (`POST /api/profiles/{id}/documents`), semantic
search, and ICP generation (`POST /api/icps/generate`) are explicitly NOT
handled here — they're built separately, later, in this same file, by
someone else. Routing below is written to fall through to `None` cleanly
for any path/method it doesn't recognize, so those additions are safe.

Mirrors the route-module conventions in `neocortex.auth.routes` /
`neocortex.llm.routes`: `handle(request, env, path, method) -> Response | None`,
JSON responses via `Response(json.dumps(...), ...)`, and `_read_json_body`
copied verbatim from `neocortex.auth.routes` (same Request shape tolerance).
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlparse

from workers import Response

from neocortex.db.d1 import D1
from neocortex.db.repos.documents import DocumentsRepo
from neocortex.db.repos.icps import VALID_STATUSES, IcpsRepo
from neocortex.db.repos.profiles import ProfilesRepo


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


async def _read_json_body(request: Any) -> dict[str, Any]:
    """Parse a JSON request body, tolerant of either Request API shape.

    Copied from `neocortex.auth.routes._read_json_body`: `workers.Request.json()`
    (python_modules/workers/request.py) always exists and is itself
    implemented as `json.loads(await self.text())`, but we guard with
    `getattr` in case a different Request shape is ever wired in here.
    """
    json_method = getattr(request, "json", None)
    if callable(json_method):
        return await json_method()
    return json.loads(await request.text())


def _query_param(request: Any, name: str) -> str:
    """Extract a single query-string parameter.

    Nothing else in this codebase parses query strings yet (checked
    `neocortex.auth.routes` and `neocortex.llm.routes` — neither does). This
    mirrors `src/entry.py::_path_of`'s URL-shape tolerance (full URL string
    vs. an object exposing attributes) and uses the same stdlib
    `urllib.parse.urlparse` already imported there, paired with `parse_qs`.
    Returns "" (never None) if the param is absent — consistent with this
    codebase's "no None" convention for optional values.
    """
    url = getattr(request, "url", None)
    raw = url if isinstance(url, str) else str(url) if url is not None else ""
    query = urlparse(raw).query
    values = parse_qs(query).get(name)
    return values[0] if values else ""


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch a `/api/profiles/*`, `/api/documents/*`, or `/api/icps/*`
    route owned by this phase, or return None so `src/entry.py`'s dispatch
    loop can try the next module / fall through to 404 or ASSETS.
    """
    if path == "/api/profiles":
        if method == "GET":
            return await _handle_list_profiles(env)
        if method == "POST":
            return await _handle_create_profile(request, env)
        return None

    if path.startswith("/api/profiles/"):
        rest = path.removeprefix("/api/profiles/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1:
            profile_id = parts[0]
            if method == "GET":
                return await _handle_get_profile(env, profile_id)
            if method == "PATCH":
                return await _handle_update_profile(request, env, profile_id)
            if method == "DELETE":
                return await _handle_delete_profile(env, profile_id)
            return None

        if len(parts) == 2 and parts[1] == "documents" and method == "GET":
            return await _handle_list_documents(env, parts[0])

        # Anything deeper (e.g. a future upload/search endpoint under this
        # profile) isn't ours.
        return None

    if path.startswith("/api/documents/"):
        rest = path.removeprefix("/api/documents/")
        if not rest or "/" in rest:
            return None
        if method == "DELETE":
            return await _handle_delete_document(env, rest)
        return None

    if path == "/api/icps" and method == "GET":
        return await _handle_list_icps(request, env)

    if path.startswith("/api/icps/"):
        rest = path.removeprefix("/api/icps/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1 and method == "GET":
            return await _handle_get_icp(env, parts[0])

        if len(parts) == 2 and parts[1] == "status" and method == "POST":
            return await _handle_set_icp_status(request, env, parts[0])

        # e.g. `/api/icps/generate` (POST) belongs to someone else.
        return None

    return None


async def _handle_list_profiles(env: Any) -> Response:
    profiles = ProfilesRepo(D1(env.DB))
    return _json_response({"ok": True, "profiles": await profiles.list()})


async def _handle_create_profile(request: Any, env: Any) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    name = (body or {}).get("name")
    if not name:
        return _json_response({"ok": False, "error": "name required"}, status=400)

    profiles = ProfilesRepo(D1(env.DB))
    created = await profiles.create(
        name=name,
        description=body.get("description", ""),
        service_areas=body.get("service_areas", ""),
        pricing=body.get("pricing", ""),
        hours=body.get("hours", ""),
        guarantees=body.get("guarantees", ""),
        benefits=body.get("benefits", ""),
        booking_rules=body.get("booking_rules", ""),
        prohibited_claims=body.get("prohibited_claims", ""),
        sales_tone=body.get("sales_tone", ""),
        services=body.get("services"),
        faqs=body.get("faqs"),
        qualification_questions=body.get("qualification_questions"),
        objection_responses=body.get("objection_responses"),
        escalation_phone=body.get("escalation_phone", ""),
        escalation_email=body.get("escalation_email", ""),
        website_url=body.get("website_url", ""),
    )
    return _json_response({"ok": True, "profile": created}, status=201)


async def _handle_get_profile(env: Any, profile_id: str) -> Response:
    profiles = ProfilesRepo(D1(env.DB))
    profile = await profiles.get(profile_id)
    if profile is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    return _json_response({"ok": True, "profile": profile})


async def _handle_update_profile(request: Any, env: Any, profile_id: str) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    profiles = ProfilesRepo(D1(env.DB))
    updated = await profiles.update(profile_id, **(body or {}))
    if updated is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    return _json_response({"ok": True, "profile": updated})


async def _handle_delete_profile(env: Any, profile_id: str) -> Response:
    profiles = ProfilesRepo(D1(env.DB))
    deleted = await profiles.delete(profile_id)
    if not deleted:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    return _json_response({"ok": True})


async def _handle_list_documents(env: Any, profile_id: str) -> Response:
    documents = DocumentsRepo(D1(env.DB))
    return _json_response(
        {"ok": True, "documents": await documents.list(profile_id)}
    )


async def _handle_delete_document(env: Any, document_id: str) -> Response:
    documents = DocumentsRepo(D1(env.DB))
    doc = await documents.get(document_id)
    if doc is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    # TODO(knowledge-pipeline): also delete the R2 object at doc["r2_key"]
    # once the R2 binding's exact Python API is confirmed (out of scope for
    # this phase — CRUD only).
    await documents.delete(document_id)
    return _json_response({"ok": True})


async def _handle_list_icps(request: Any, env: Any) -> Response:
    profile_id = _query_param(request, "profile_id")
    icps = IcpsRepo(D1(env.DB))
    return _json_response({"ok": True, "icps": await icps.list(profile_id)})


async def _handle_get_icp(env: Any, icp_id: str) -> Response:
    icps = IcpsRepo(D1(env.DB))
    icp = await icps.get(icp_id)
    if icp is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    return _json_response({"ok": True, "icp": icp})


async def _handle_set_icp_status(request: Any, env: Any, icp_id: str) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    status = (body or {}).get("status")
    if status not in VALID_STATUSES:
        return _json_response(
            {"ok": False, "error": f"status must be one of {VALID_STATUSES}"},
            status=400,
        )

    icps = IcpsRepo(D1(env.DB))
    updated = await icps.set_status(icp_id, status)
    if updated is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)
    return _json_response({"ok": True, "icp": updated})
