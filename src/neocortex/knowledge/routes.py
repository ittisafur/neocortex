"""HTTP routes for the `company knowledge` vertical (Atlas Phase 1).

This module owns the plain CRUD surfaces for `company_profiles` and
`knowledge_documents`/`icps` — see the repo classes in
`neocortex.db.repos.{profiles,documents,chunks,icps}` for the underlying data
access — plus one upload/ingestion-kickoff route,
`POST /api/profiles/{id}/documents` (JSON body with base64 content; see
that handler's docstring for why no multipart parsing is used here).
Actual text-extraction/chunking/embedding logic lives in
`neocortex.knowledge.ingestion` and runs durably via the `knowledge_index`
Workflow job type (`neocortex.jobs.routes`) — this module only validates the
upload, writes the R2 object, and kicks off that job. Semantic search and
ICP generation (`POST /api/icps/generate`) are explicitly NOT handled here
— they're built separately, later, in this same file, by someone else.
Routing below is written to fall through to `None` cleanly for any
path/method it doesn't recognize, so those additions are safe.

Mirrors the route-module conventions in `neocortex.auth.routes` /
`neocortex.llm.routes`: `handle(request, env, path, method) -> Response | None`,
JSON responses via `Response(json.dumps(...), ...)`, and `_read_json_body`
copied verbatim from `neocortex.auth.routes` (same Request shape tolerance).
"""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlparse

from workers import Response

from neocortex.db.d1 import D1
from neocortex.db.repos.documents import DocumentsRepo
from neocortex.db.repos.icps import VALID_STATUSES, IcpsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.knowledge.ingestion import document_object_key

# Port of `MAX_DOC_BYTES` in `atlas-legacy/src/services/knowledge.ts`.
MAX_DOC_BYTES = 4 * 1024 * 1024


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

        if len(parts) == 2 and parts[1] == "documents":
            if method == "GET":
                return await _handle_list_documents(env, parts[0])
            if method == "POST":
                return await _handle_upload_document(request, env, parts[0])
            return None

        # Anything deeper (e.g. a future search endpoint under this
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


async def _handle_upload_document(request: Any, env: Any, profile_id: str) -> Response:
    """`POST /api/profiles/{id}/documents` — kicks off durable ingestion.

    Takes a JSON body (NOT multipart/form-data) on purpose: multipart
    parsing against this repo's Pyodide `Request` API has no precedent
    anywhere else in this codebase (checked), while `_read_json_body` is
    already proven to work for every other route in this file. Body shape:

        { "filename": "contract.pdf",
          "content_type": "application/pdf",
          "content_base64": "<base64>" }

    Flow: validate profile exists (404) -> validate required fields (400)
    -> decode + size-cap base64 (400 if over `MAX_DOC_BYTES`) -> create the
    `knowledge_documents` row -> compute+store the real R2 key (needs the
    row's generated id, so this is a create-then-rekey, same as
    `atlas-legacy/src/routes/knowledge.ts`'s upload handler) -> write the
    R2 object (binding call shape UNVERIFIED, see `neocortex.knowledge.ingestion`
    module docstring) -> create a `knowledge_index` job + Workflow instance
    (UNVERIFIED `.create()` params shape — see final report) -> 201 with
    `{document, job_id}` for the caller to poll via `GET /api/jobs/{job_id}`.
    """
    profiles = ProfilesRepo(D1(env.DB))
    profile = await profiles.get(profile_id)
    if profile is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    filename = body.get("filename")
    content_base64 = body.get("content_base64")
    if not filename or not content_base64:
        return _json_response(
            {"ok": False, "error": "filename and content_base64 required"}, status=400
        )

    try:
        raw = base64.b64decode(content_base64)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "content_base64 is not valid base64"}, status=400)

    if len(raw) > MAX_DOC_BYTES:
        return _json_response(
            {"ok": False, "error": f"file exceeds {MAX_DOC_BYTES} bytes"}, status=400
        )

    content_type = body.get("content_type") or "application/octet-stream"

    documents = DocumentsRepo(D1(env.DB))
    # Placeholder r2_key — `document_object_key` needs the row's generated
    # id, which only exists after `create()`. Re-keyed immediately below.
    doc = await documents.create(
        profile_id=profile_id,
        filename=filename,
        r2_key="",
        content_type=content_type,
        byte_size=len(raw),
    )

    final_key = document_object_key(profile_id, doc["id"], filename)
    if final_key != doc["r2_key"]:
        await documents.set_r2_key(doc["id"], final_key)

    # UNVERIFIED BINDING CALL SHAPE: `env.KNOWLEDGE.put()`'s documented JS
    # API accepts an `httpMetadata: { contentType }` options object as a
    # third positional/keyword arg; no R2 usage precedent elsewhere in
    # this repo to confirm the exact Python call shape against. Flagged
    # for live-deploy verification (same category as the other binding
    # guesses in `neocortex.knowledge.ingestion`).
    try:
        await env.KNOWLEDGE.put(final_key, raw, httpMetadata={"contentType": content_type})
    except TypeError:
        # Binding may not accept `httpMetadata` as a kwarg in this exact
        # shape — fall back to the two-positional-arg form rather than
        # fail the whole upload over a content-type hint.
        await env.KNOWLEDGE.put(final_key, raw)

    jobs = JobsRepo(D1(env.DB))
    job_id = await jobs.create(
        type="knowledge_index",
        entity_type="document",
        entity_id=doc["id"],
        payload={"document_id": doc["id"]},
    )

    # UNVERIFIED BINDING CALL SHAPE: whether `.create()` takes
    # `{"params": {...}}` as shown, vs. some other params-passing
    # convention — `SpikeWorkflow`'s `.create()` (jobs/routes.py) takes no
    # args at all, so there's no in-repo precedent for a parameterized
    # Workflow `.create()` call either. Flagged for live-deploy
    # verification.
    if hasattr(env, "KNOWLEDGE_INDEX_WORKFLOW"):
        instance = await env.KNOWLEDGE_INDEX_WORKFLOW.create(
            {"params": {"document_id": doc["id"]}}
        )
        instance_id = str(getattr(instance, "id", instance))
        await jobs.set_workflow_instance(job_id, instance_id)
        await jobs.update_status(job_id, "running")

    refreshed = await documents.get(doc["id"])
    return _json_response({"ok": True, "document": refreshed, "job_id": job_id}, status=201)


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
