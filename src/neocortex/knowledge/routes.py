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
"""

from __future__ import annotations

import base64
from typing import Any

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import get_db, get_env, json_body, query_param, require_operator
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.db.repos.documents import DocumentsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.knowledge.ingestion import _read_r2_object_bytes, document_object_key
from neocortex.knowledge.schemas import (
    CreateProfileBody,
    KnowledgeIndexJobPayload,
    PatchDocumentBody,
    PatchProfileBody,
    SetIcpStatusBody,
    UploadDocumentBody,
)

# Port of `MAX_DOC_BYTES` in `atlas-legacy/src/services/knowledge.ts`.
MAX_DOC_BYTES = 4 * 1024 * 1024

router = domain_router(
    errors=ErrorStyle(shape="ok_error"),
    auth=require_operator,
)


async def _put_knowledge_object(env: Any, key: str, raw: bytes, content_type: str) -> None:
    try:
        await env.KNOWLEDGE.put(key, raw, httpMetadata={"contentType": content_type})
    except TypeError:
        await env.KNOWLEDGE.put(key, raw)


async def _kickoff_knowledge_index(env: Any, db: Any, document_id: str) -> str:
    payload = KnowledgeIndexJobPayload(document_id=document_id).model_dump()
    jobs = JobsRepo(db)
    job_id = await jobs.create(
        type="knowledge_index",
        entity_type="document",
        entity_id=document_id,
        payload=payload,
    )
    if hasattr(env, "KNOWLEDGE_INDEX_WORKFLOW"):
        await jobs.start_workflow(
            job_id, env.KNOWLEDGE_INDEX_WORKFLOW, payload
        )
    return job_id


async def _load_profile(profile_id: str, db: Any = Depends(get_db)) -> dict:
    profile = await ProfilesRepo(db).get(profile_id)
    if profile is None:
        raise ApiError(404, {"ok": False, "error": "not found"})
    return profile


async def _load_document(document_id: str, db: Any = Depends(get_db)) -> dict:
    doc = await DocumentsRepo(db).get(document_id)
    if doc is None:
        raise ApiError(404, {"ok": False, "error": "not found"})
    return doc


@router.get("/api/profiles")
async def list_profiles(db: Any = Depends(get_db)) -> Response:
    profiles = ProfilesRepo(db)
    return json_response({"ok": True, "profiles": await profiles.list()})


@router.post("/api/profiles")
async def create_profile(
    body: CreateProfileBody = json_body(CreateProfileBody),
    db: Any = Depends(get_db),
) -> Response:
    profiles = ProfilesRepo(db)
    created = await profiles.create(
        name=body.name,
        description=body.description,
        service_areas=body.service_areas,
        pricing=body.pricing,
        hours=body.hours,
        guarantees=body.guarantees,
        benefits=body.benefits,
        booking_rules=body.booking_rules,
        prohibited_claims=body.prohibited_claims,
        sales_tone=body.sales_tone,
        services=body.services,
        faqs=body.faqs,
        qualification_questions=body.qualification_questions,
        objection_responses=body.objection_responses,
        escalation_phone=body.escalation_phone,
        escalation_email=body.escalation_email,
        website_url=body.website_url,
        kind=body.kind,
    )
    return json_response({"ok": True, "profile": created}, status=201)


@router.get("/api/profiles/{profile_id}")
async def get_profile(profile_id: str, db: Any = Depends(get_db)) -> Response:
    profiles = ProfilesRepo(db)
    profile = await profiles.get(profile_id)
    if profile is None:
        return json_response({"ok": False, "error": "not found"}, status=404)
    return json_response({"ok": True, "profile": profile})


@router.patch("/api/profiles/{profile_id}")
async def update_profile(
    profile_id: str,
    body: PatchProfileBody = json_body(PatchProfileBody),
    db: Any = Depends(get_db),
) -> Response:
    patch = body.model_dump(exclude_unset=True)
    profiles = ProfilesRepo(db)
    updated = await profiles.update(profile_id, **patch)
    if updated is None:
        return json_response({"ok": False, "error": "not found"}, status=404)
    return json_response({"ok": True, "profile": updated})


@router.delete("/api/profiles/{profile_id}")
async def delete_profile(profile_id: str, db: Any = Depends(get_db)) -> Response:
    profiles = ProfilesRepo(db)
    deleted = await profiles.delete(profile_id)
    if not deleted:
        return json_response({"ok": False, "error": "not found"}, status=404)
    return json_response({"ok": True})


@router.get("/api/profiles/{profile_id}/documents")
async def list_documents(profile_id: str, db: Any = Depends(get_db)) -> Response:
    documents = DocumentsRepo(db)
    return json_response(
        {"ok": True, "documents": await documents.list(profile_id)}
    )


@router.post("/api/profiles/{profile_id}/documents")
async def upload_document(
    request: Request,
    profile: dict = Depends(_load_profile),
    body: UploadDocumentBody = json_body(UploadDocumentBody),
    db: Any = Depends(get_db),
) -> Response:
    """`POST /api/profiles/{id}/documents` — kicks off durable ingestion.

    Takes a JSON body (NOT multipart/form-data) on purpose: multipart
    parsing against this repo's Pyodide `Request` API has no precedent
    anywhere else in this codebase (checked), while JSON bodies are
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
    filename = body.filename
    content_base64 = body.content_base64
    if not filename or not content_base64:
        return json_response(
            {"ok": False, "error": "filename and content_base64 required"}, status=400
        )

    try:
        raw = base64.b64decode(content_base64)
    except (ValueError, TypeError):
        return json_response(
            {"ok": False, "error": "content_base64 is not valid base64"}, status=400
        )

    if len(raw) > MAX_DOC_BYTES:
        return json_response(
            {"ok": False, "error": f"file exceeds {MAX_DOC_BYTES} bytes"}, status=400
        )

    content_type = body.content_type or "application/octet-stream"
    profile_id = profile["id"]

    documents = DocumentsRepo(db)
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

    env = get_env(request)
    await _put_knowledge_object(env, final_key, raw, content_type)

    job_id = await _kickoff_knowledge_index(env, db, doc["id"])

    refreshed = await documents.get(doc["id"])
    return json_response(
        {"ok": True, "document": refreshed, "job_id": job_id}, status=201
    )


@router.patch("/api/documents/{document_id}")
async def patch_document(
    request: Request,
    document_id: str,
    doc: dict = Depends(_load_document),
    body: PatchDocumentBody = json_body(PatchDocumentBody),
    db: Any = Depends(get_db),
) -> Response:
    """`PATCH /api/documents/{id}` — edit metadata, move profile, replace bytes."""
    documents = DocumentsRepo(db)
    fields = body.model_fields_set
    raw_body = body.model_dump()

    new_filename = raw_body.get("filename") if "filename" in fields else doc["filename"]
    if "filename" in fields and not new_filename:
        return json_response(
            {"ok": False, "error": "filename must be non-empty"}, status=400
        )

    target_profile_id = (
        raw_body.get("profile_id") if "profile_id" in fields else doc["profile_id"]
    )
    if target_profile_id != doc["profile_id"]:
        profiles = ProfilesRepo(db)
        if await profiles.get(target_profile_id) is None:
            return json_response(
                {"ok": False, "error": "profile not found"}, status=404
            )

    content_base64 = raw_body.get("content_base64")
    content_changed = content_base64 is not None
    raw: bytes | None = None
    content_type = doc["content_type"]
    byte_size: int | None = None

    if content_changed:
        try:
            raw = base64.b64decode(content_base64)
        except (ValueError, TypeError):
            return json_response(
                {"ok": False, "error": "content_base64 is not valid base64"},
                status=400,
            )
        if len(raw) > MAX_DOC_BYTES:
            return json_response(
                {"ok": False, "error": f"file exceeds {MAX_DOC_BYTES} bytes"},
                status=400,
            )
        content_type = (
            raw_body.get("content_type")
            or doc["content_type"]
            or "application/octet-stream"
        )
        byte_size = len(raw)

    new_r2_key = document_object_key(target_profile_id, document_id, new_filename)
    r2_key_changed = new_r2_key != doc["r2_key"]

    meta_changed = (
        new_filename != doc["filename"]
        or target_profile_id != doc["profile_id"]
        or content_changed
        or r2_key_changed
    )

    if "reindex" in fields:
        do_reindex = bool(raw_body["reindex"])
    else:
        do_reindex = content_changed

    if not meta_changed and not do_reindex:
        return json_response({"ok": False, "error": "no updates"}, status=400)

    env = get_env(request)
    if content_changed:
        assert raw is not None
        await _put_knowledge_object(env, new_r2_key, raw, content_type)
    elif r2_key_changed:
        obj = await env.KNOWLEDGE.get(doc["r2_key"])
        if obj is None:
            return json_response(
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
        response["job_id"] = await _kickoff_knowledge_index(env, db, document_id)
    return json_response(response)


@router.delete("/api/documents/{document_id}")
async def delete_document(
    document_id: str, db: Any = Depends(get_db)
) -> Response:
    documents = DocumentsRepo(db)
    doc = await documents.get(document_id)
    if doc is None:
        return json_response({"ok": False, "error": "not found"}, status=404)

    # TODO(knowledge-pipeline): also delete the R2 object at doc["r2_key"]
    # once the R2 binding's exact Python API is confirmed (out of scope for
    # this phase — CRUD only).
    await documents.delete(document_id)
    return json_response({"ok": True})


@router.get("/api/icps")
async def list_icps(request: Request, db: Any = Depends(get_db)) -> Response:
    profile_id = query_param(request, "profile_id")
    icps = IcpsRepo(db)
    return json_response({"ok": True, "icps": await icps.list(profile_id)})


@router.get("/api/icps/{icp_id}")
async def get_icp(icp_id: str, db: Any = Depends(get_db)) -> Response:
    icps = IcpsRepo(db)
    icp = await icps.get(icp_id)
    if icp is None:
        return json_response({"ok": False, "error": "not found"}, status=404)
    return json_response({"ok": True, "icp": icp})


@router.post("/api/icps/{icp_id}/status")
async def set_icp_status(
    icp_id: str,
    body: SetIcpStatusBody = json_body(SetIcpStatusBody),
    db: Any = Depends(get_db),
) -> Response:
    icps = IcpsRepo(db)
    updated = await icps.set_status(icp_id, body.status)
    if updated is None:
        return json_response({"ok": False, "error": "not found"}, status=404)
    return json_response({"ok": True, "icp": updated})
