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

from neocortex.auth.middleware import require_operator_auth
from neocortex.db.d1 import D1
from neocortex.db.repos.documents import DocumentsRepo
from neocortex.db.repos.icps import VALID_STATUSES, IcpsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.profiles import (
    DEFAULT_PROFILE_KIND,
    PROFILE_KINDS,
    ProfilesRepo,
    normalize_kind,
)
from neocortex.knowledge.ingestion import _read_r2_object_bytes, document_object_key

# Port of `MAX_DOC_BYTES` in `atlas-legacy/src/services/knowledge.ts`.
MAX_DOC_BYTES = 4 * 1024 * 1024


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body), status=status, headers={"content-type": "application/json"}
    )


async def _put_knowledge_object(env: Any, key: str, raw: bytes, content_type: str) -> None:
    try:
        await env.KNOWLEDGE.put(key, raw, httpMetadata={"contentType": content_type})
    except TypeError:
        await env.KNOWLEDGE.put(key, raw)


async def _kickoff_knowledge_index(env: Any, document_id: str) -> str:
    jobs = JobsRepo(D1(env.DB))
    job_id = await jobs.create(
        type="knowledge_index",
        entity_type="document",
        entity_id=document_id,
        payload={"document_id": document_id},
    )
    if hasattr(env, "KNOWLEDGE_INDEX_WORKFLOW"):
        instance = await env.KNOWLEDGE_INDEX_WORKFLOW.create(
            {"params": {"document_id": document_id}}
        )
        instance_id = str(getattr(instance, "id", instance))
        await jobs.set_workflow_instance(job_id, instance_id)
        await jobs.update_status(job_id, "running")
    return job_id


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


def _owns(path: str, method: str) -> bool:
    if path == "/api/profiles":
        return method in ("GET", "POST")

    if path.startswith("/api/profiles/"):
        rest = path.removeprefix("/api/profiles/")
        parts = [p for p in rest.split("/") if p]
        if len(parts) == 1:
            return method in ("GET", "PATCH", "DELETE")
        if len(parts) == 2 and parts[1] == "documents":
            return method in ("GET", "POST")
        return False

    if path.startswith("/api/documents/"):
        rest = path.removeprefix("/api/documents/")
        if not rest or "/" in rest:
            return False
        return method in ("DELETE", "PATCH")

    if path == "/api/icps" and method == "GET":
        return True

    if path.startswith("/api/icps/"):
        rest = path.removeprefix("/api/icps/")
        parts = [p for p in rest.split("/") if p]
        if len(parts) == 1 and method == "GET":
            return True
        if len(parts) == 2 and parts[1] == "status" and method == "POST":
            return True
        return False

    return False


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch a `/api/profiles/*`, `/api/documents/*`, or `/api/icps/*`
    route owned by this phase, or return None so `src/entry.py`'s dispatch
    loop can try the next module / fall through to 404 or ASSETS.
    """
    if not _owns(path, method):
        return None

    denied = await require_operator_auth(request, env)
    if denied is not None:
        return denied

    if path == "/api/profiles":
        if method == "GET":
            return await _handle_list_profiles(env)
        return await _handle_create_profile(request, env)

    if path.startswith("/api/profiles/"):
        rest = path.removeprefix("/api/profiles/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1:
            profile_id = parts[0]
            if method == "GET":
                return await _handle_get_profile(env, profile_id)
            if method == "PATCH":
                return await _handle_update_profile(request, env, profile_id)
            return await _handle_delete_profile(env, profile_id)

        if len(parts) == 2 and parts[1] == "documents":
            if method == "GET":
                return await _handle_list_documents(env, parts[0])
            return await _handle_upload_document(request, env, parts[0])

        return None

    if path.startswith("/api/documents/"):
        rest = path.removeprefix("/api/documents/")
        if method == "DELETE":
            return await _handle_delete_document(env, rest)
        return await _handle_patch_document(request, env, rest)

    if path == "/api/icps" and method == "GET":
        return await _handle_list_icps(request, env)

    if path.startswith("/api/icps/"):
        rest = path.removeprefix("/api/icps/")
        parts = [p for p in rest.split("/") if p]

        if len(parts) == 1 and method == "GET":
            return await _handle_get_icp(env, parts[0])

        if len(parts) == 2 and parts[1] == "status" and method == "POST":
            return await _handle_set_icp_status(request, env, parts[0])

        return None

    return None


_INVALID_KIND = "kind must be one of: " + ", ".join(PROFILE_KINDS)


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

    kind = normalize_kind(body.get("kind", DEFAULT_PROFILE_KIND))
    if kind is None:
        return _json_response({"ok": False, "error": _INVALID_KIND}, status=400)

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
        kind=kind,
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

    patch = dict(body or {})
    if "kind" in patch:
        kind = normalize_kind(patch["kind"])
        if kind is None:
            return _json_response({"ok": False, "error": _INVALID_KIND}, status=400)
        patch["kind"] = kind

    profiles = ProfilesRepo(D1(env.DB))
    updated = await profiles.update(profile_id, **patch)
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
    await _put_knowledge_object(env, final_key, raw, content_type)

    job_id = await _kickoff_knowledge_index(env, doc["id"])

    refreshed = await documents.get(doc["id"])
    return _json_response({"ok": True, "document": refreshed, "job_id": job_id}, status=201)


async def _handle_patch_document(request: Any, env: Any, document_id: str) -> Response:
    """`PATCH /api/documents/{id}` — edit metadata, move profile, replace bytes."""
    documents = DocumentsRepo(D1(env.DB))
    doc = await documents.get(document_id)
    if doc is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    old_profile_id = doc["profile_id"]

    new_filename = body.get("filename") if "filename" in body else doc["filename"]
    if "filename" in body and not new_filename:
        return _json_response({"ok": False, "error": "filename must be non-empty"}, status=400)

    target_profile_id = body.get("profile_id") if "profile_id" in body else doc["profile_id"]
    if target_profile_id != doc["profile_id"]:
        profiles = ProfilesRepo(D1(env.DB))
        if await profiles.get(target_profile_id) is None:
            return _json_response({"ok": False, "error": "profile not found"}, status=404)

    content_base64 = body.get("content_base64")
    content_changed = content_base64 is not None
    raw: bytes | None = None
    content_type = doc["content_type"]
    byte_size: int | None = None

    if content_changed:
        try:
            raw = base64.b64decode(content_base64)
        except (ValueError, TypeError):
            return _json_response(
                {"ok": False, "error": "content_base64 is not valid base64"}, status=400
            )
        if len(raw) > MAX_DOC_BYTES:
            return _json_response(
                {"ok": False, "error": f"file exceeds {MAX_DOC_BYTES} bytes"}, status=400
            )
        content_type = body.get("content_type") or doc["content_type"] or "application/octet-stream"
        byte_size = len(raw)

    new_r2_key = document_object_key(target_profile_id, document_id, new_filename)
    r2_key_changed = new_r2_key != doc["r2_key"]

    meta_changed = (
        new_filename != doc["filename"]
        or target_profile_id != doc["profile_id"]
        or content_changed
        or r2_key_changed
    )

    if "reindex" in body:
        do_reindex = bool(body["reindex"])
    else:
        do_reindex = content_changed

    if not meta_changed and not do_reindex:
        return _json_response({"ok": False, "error": "no updates"}, status=400)

    if content_changed:
        assert raw is not None
        await _put_knowledge_object(env, new_r2_key, raw, content_type)
    elif r2_key_changed:
        obj = await env.KNOWLEDGE.get(doc["r2_key"])
        if obj is None:
            return _json_response(
                {"ok": False, "error": "document missing from storage"}, status=400
            )
        existing_bytes = await _read_r2_object_bytes(obj)
        await _put_knowledge_object(env, new_r2_key, existing_bytes, content_type)

    update_kwargs: dict[str, Any] = {}
    if new_filename != doc["filename"]:
        update_kwargs["filename"] = new_filename
    if target_profile_id != doc["profile_id"]:
        update_kwargs["profile_id"] = target_profile_id
    if content_changed:
        update_kwargs["content_type"] = content_type
        update_kwargs["byte_size"] = byte_size
    if r2_key_changed or content_changed:
        update_kwargs["r2_key"] = new_r2_key

    updated = doc
    if update_kwargs:
        updated = await documents.update_meta(document_id, **update_kwargs)
        assert updated is not None

    response: dict[str, Any] = {"ok": True, "document": updated}
    if do_reindex:
        response["job_id"] = await _kickoff_knowledge_index(env, document_id)
    return _json_response(response)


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
