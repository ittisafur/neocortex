"""Dispatch-level tests for `neocortex.knowledge.routes.handle` against a
hand-written `FakeD1` — no real D1 binding, no Pyodide, no real `workers`
import (see `tests/knowledge/conftest.py` for the fake `workers.Response`
module installed for this test package only).
"""

from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

import sys

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from sqlite_fakes import KnowledgeSqlite as FakeD1
from support import call as handle



class _FakeR2Object:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def blob(self) -> "_FakeR2Blob":
        return _FakeR2Blob(self._data)


class _FakeR2Blob:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def bytes(self) -> bytes:
        return self._data


class FakeR2Bucket:
    """Fake for `env.KNOWLEDGE` — `.put()` / `.get()` for upload and patch."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def put(self, key: str, value: bytes, **_kwargs) -> None:
        self.objects[key] = value

    async def get(self, key: str) -> _FakeR2Object | None:
        data = self.objects.get(key)
        if data is None:
            return None
        return _FakeR2Object(data)


class FakeWorkflowInstance:
    def __init__(self, instance_id: str) -> None:
        self.id = instance_id


class FakeWorkflowBinding:
    """Fake for `env.KNOWLEDGE_INDEX_WORKFLOW` — `.create(params)` ->
    a new instance with `.id`, mirroring `_FakeWorkflowBinding` in
    `tests/jobs/test_routes.py` but accepting the params-passing shape
    this route guesses at (`{"params": {...}}`)."""

    def __init__(self) -> None:
        self._next = 0
        self.create_calls: list[Any] = []

    async def create(self, *args: Any, **kwargs: Any) -> FakeWorkflowInstance:
        self.create_calls.append(args[0] if args else kwargs)
        self._next += 1
        return FakeWorkflowInstance(f"wf-knowledge-{self._next}")


class FakeEnv:
    def __init__(
        self,
        db: FakeD1,
        r2: FakeR2Bucket | None = None,
        workflow: FakeWorkflowBinding | None = None,
    ) -> None:
        self.DB = db
        self.KNOWLEDGE = r2 if r2 is not None else FakeR2Bucket()
        self.AGENT_API_TOKEN = "test-agent-token"
        if workflow is not None:
            self.KNOWLEDGE_INDEX_WORKFLOW = workflow


class FakeRequest:
    """Stand-in for `workers.Request` — just enough surface for
    `neocortex.knowledge.routes` (`.json()`, `.url`)."""

    def __init__(
        self,
        url: str = "https://worker.example/api",
        body: Any = None,
        headers: dict | None = None,
    ) -> None:
        self.url = url
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


def _auth_headers(env: FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


@pytest.mark.asyncio
async def test_unrecognized_path_falls_through_to_none():
    env = FakeEnv(FakeD1())
    other = await handle(FakeRequest(), env, "/api/not-ours", "GET")
    assert other.status == 404
    generate = await handle(FakeRequest(), env, "/api/icps/generate", "POST")
    assert generate.status == 401
    search = await handle(FakeRequest(), env, "/api/profiles/prof_1/search", "POST")
    assert search.status == 404


@pytest.mark.asyncio
async def test_requires_auth_without_bearer():
    env = FakeEnv(FakeD1())
    resp = await handle(FakeRequest(), env, "/api/profiles", "GET")
    assert resp.status == 401


@pytest.mark.asyncio
async def test_create_and_list_profiles():
    env = FakeEnv(FakeD1())

    create_resp = await handle(
        FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST"
    )
    assert create_resp.status == 201
    created = json.loads(create_resp.body)["profile"]
    assert created["name"] == "Acme"

    list_resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/profiles", "GET")
    assert list_resp.status == 200
    body = json.loads(list_resp.body)
    assert body["ok"] is True
    assert len(body["profiles"]) == 1


@pytest.mark.asyncio
async def test_create_profile_requires_name():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(body={}, headers=_auth_headers(env)), env, "/api/profiles", "POST")

    assert resp.status == 400


@pytest.mark.asyncio
async def test_create_profile_defaults_kind_to_freelancer():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(body={"name": "Jane"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")

    assert resp.status == 201
    assert json.loads(resp.body)["profile"]["kind"] == "freelancer"


@pytest.mark.asyncio
async def test_create_profile_accepts_agency_kind_case_insensitively():
    env = FakeEnv(FakeD1())

    resp = await handle(
        FakeRequest(body={"name": "Northwind", "kind": " Agency "}, headers=_auth_headers(env)),
        env,
        "/api/profiles",
        "POST",
    )

    assert resp.status == 201
    assert json.loads(resp.body)["profile"]["kind"] == "agency"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_kind", ["studio", "", None, 3, ["agency"]])
async def test_create_profile_rejects_invalid_kind(bad_kind):
    db = FakeD1()
    env = FakeEnv(db)

    resp = await handle(
        FakeRequest(body={"name": "Jane", "kind": bad_kind}, headers=_auth_headers(env)),
        env,
        "/api/profiles",
        "POST",
    )

    assert resp.status == 400
    assert "kind must be one of: freelancer, agency" in json.loads(resp.body)["error"]
    assert db.profiles == {}


@pytest.mark.asyncio
async def test_patch_profile_kind_validates_and_updates():
    env = FakeEnv(FakeD1())
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    path = f"/api/profiles/{created['id']}"

    bad = await handle(FakeRequest(body={"kind": "enterprise"}, headers=_auth_headers(env)), env, path, "PATCH")
    assert bad.status == 400

    ok = await handle(FakeRequest(body={"kind": "agency"}, headers=_auth_headers(env)), env, path, "PATCH")
    assert ok.status == 200
    assert json.loads(ok.body)["profile"]["kind"] == "agency"

    # A patch that omits kind keeps the stored value.
    renamed = await handle(FakeRequest(body={"name": "Acme Co"}, headers=_auth_headers(env)), env, path, "PATCH")
    assert json.loads(renamed.body)["profile"]["kind"] == "agency"


@pytest.mark.asyncio
async def test_get_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/profiles/does-not-exist", "GET")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_get_update_delete_profile_round_trip():
    env = FakeEnv(FakeD1())
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    get_resp = await handle(FakeRequest(headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}", "GET")
    assert get_resp.status == 200
    assert json.loads(get_resp.body)["profile"]["id"] == profile_id

    patch_resp = await handle(
        FakeRequest(body={"name": "Acme Renamed"}, headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}", "PATCH"
    )
    assert patch_resp.status == 200
    assert json.loads(patch_resp.body)["profile"]["name"] == "Acme Renamed"

    delete_resp = await handle(FakeRequest(headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}", "DELETE")
    assert delete_resp.status == 200
    assert json.loads(delete_resp.body) == {"ok": True}

    missing_resp = await handle(FakeRequest(headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}", "GET")
    assert missing_resp.status == 404


@pytest.mark.asyncio
async def test_patch_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(body={"name": "x"}, headers=_auth_headers(env)), env, "/api/profiles/does-not-exist", "PATCH")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_delete_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/profiles/does-not-exist", "DELETE")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_list_documents_for_profile():
    db = FakeD1()
    env = FakeEnv(db)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": created["id"],
        "filename": "a.pdf",
        "r2_key": "k/a",
        "content_type": "application/pdf",
        "byte_size": 10,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, f"/api/profiles/{created['id']}/documents", "GET")

    assert resp.status == 200
    docs = json.loads(resp.body)["documents"]
    assert len(docs) == 1
    assert docs[0]["id"] == "doc_1"


@pytest.mark.asyncio
async def test_delete_document_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/documents/does-not-exist", "DELETE")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_delete_document_removes_it():
    db = FakeD1()
    env = FakeEnv(db)
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": "prof_1",
        "filename": "a.pdf",
        "r2_key": "k/a",
        "content_type": "application/pdf",
        "byte_size": 10,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/documents/doc_1", "DELETE")

    assert resp.status == 200
    assert json.loads(resp.body) == {"ok": True}
    assert "doc_1" not in db.documents


@pytest.mark.asyncio
async def test_list_icps_without_profile_id_query_param():
    db = FakeD1()
    env = FakeEnv(db)
    db.icps["icp_1"] = {
        "id": "icp_1",
        "profile_id": "prof_1",
        "version": 1,
        "status": "draft",
        "title": "t",
        "prompt": "p",
        "icp_json": "{}",
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    resp = await handle(FakeRequest(url="https://worker.example/api/icps", headers=_auth_headers(env)), env, "/api/icps", "GET")

    assert resp.status == 200
    icps = json.loads(resp.body)["icps"]
    assert len(icps) == 1
    assert icps[0]["icp"] == {}


@pytest.mark.asyncio
async def test_list_icps_filters_by_profile_id_query_param():
    db = FakeD1()
    env = FakeEnv(db)
    db.icps["icp_1"] = {
        "id": "icp_1",
        "profile_id": "prof_1",
        "version": 1,
        "status": "draft",
        "title": "t",
        "prompt": "p",
        "icp_json": "{}",
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    db.icps["icp_2"] = {
        "id": "icp_2",
        "profile_id": "prof_2",
        "version": 1,
        "status": "draft",
        "title": "t2",
        "prompt": "p",
        "icp_json": "{}",
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    resp = await handle(
        FakeRequest(url="https://worker.example/api/icps?profile_id=prof_1", headers=_auth_headers(env)), env, "/api/icps", "GET"
    )

    assert resp.status == 200
    icps = json.loads(resp.body)["icps"]
    assert [i["id"] for i in icps] == ["icp_1"]


@pytest.mark.asyncio
async def test_get_icp_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/icps/does-not-exist", "GET")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_get_icp_found():
    db = FakeD1()
    env = FakeEnv(db)
    db.icps["icp_1"] = {
        "id": "icp_1",
        "profile_id": "prof_1",
        "version": 1,
        "status": "draft",
        "title": "t",
        "prompt": "p",
        "icp_json": json.dumps({"call_opener": "hi"}),
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/icps/icp_1", "GET")

    assert resp.status == 200
    assert json.loads(resp.body)["icp"]["icp"] == {"call_opener": "hi"}


@pytest.mark.asyncio
async def test_set_icp_status_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(
        FakeRequest(body={"status": "approved"}, headers=_auth_headers(env)), env, "/api/icps/does-not-exist/status", "POST"
    )

    assert resp.status == 404


@pytest.mark.asyncio
async def test_set_icp_status_400_on_invalid_status():
    db = FakeD1()
    env = FakeEnv(db)
    db.icps["icp_1"] = {
        "id": "icp_1",
        "profile_id": "prof_1",
        "version": 1,
        "status": "draft",
        "title": "t",
        "prompt": "p",
        "icp_json": "{}",
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    resp = await handle(
        FakeRequest(body={"status": "not-a-real-status"}, headers=_auth_headers(env)), env, "/api/icps/icp_1/status", "POST"
    )

    assert resp.status == 400


@pytest.mark.asyncio
async def test_set_icp_status_to_approved_succeeds():
    db = FakeD1()
    env = FakeEnv(db)
    db.icps["icp_1"] = {
        "id": "icp_1",
        "profile_id": "prof_1",
        "version": 1,
        "status": "draft",
        "title": "t",
        "prompt": "p",
        "icp_json": "{}",
        "approved_at": "",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    resp = await handle(
        FakeRequest(body={"status": "approved"}, headers=_auth_headers(env)), env, "/api/icps/icp_1/status", "POST"
    )

    assert resp.status == 200
    body = json.loads(resp.body)
    assert body["icp"]["status"] == "approved"
    assert body["icp"]["approved_at"] != ""


# ---------------------------------------------------------------------------
# POST /api/profiles/{id}/documents — upload + durable ingestion kickoff
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_upload_document_happy_path_returns_201_with_job_id():
    db = FakeD1()
    workflow = FakeWorkflowBinding()
    env = FakeEnv(db, workflow=workflow)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    raw_bytes = b"%PDF-1.4 totally a pdf"
    body = {
        "filename": "contract.pdf",
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
    }

    resp = await handle(
        FakeRequest(body=body, headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}/documents", "POST"
    )

    assert resp.status == 201
    payload = json.loads(resp.body)
    assert payload["ok"] is True
    assert "job_id" in payload
    doc = payload["document"]
    assert doc["profile_id"] == profile_id
    assert doc["filename"] == "contract.pdf"
    assert doc["r2_key"] == f"knowledge/{profile_id}/{doc['id']}/contract.pdf"

    # The R2 object was actually written at the final (re-keyed) location.
    assert env.KNOWLEDGE.objects[doc["r2_key"]] == raw_bytes

    # The job row is linked to a live Workflow instance and marked running.
    job_row = db.jobs[payload["job_id"]]
    assert job_row["type"] == "knowledge_index"
    assert job_row["entity_id"] == doc["id"]
    assert job_row["status"] == "running"
    assert job_row["workflow_instance_id"] == "wf-knowledge-1"
    assert workflow.create_calls == [{"params": {"document_id": doc["id"], "job_id": payload["job_id"]}}]


@pytest.mark.asyncio
async def test_upload_document_404_for_unknown_profile():
    env = FakeEnv(FakeD1())

    body = {
        "filename": "contract.pdf",
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(b"hi").decode("ascii"),
    }
    resp = await handle(
        FakeRequest(body=body, headers=_auth_headers(env)), env, "/api/profiles/does-not-exist/documents", "POST"
    )

    assert resp.status == 404


@pytest.mark.asyncio
async def test_upload_document_400_when_missing_required_fields():
    db = FakeD1()
    env = FakeEnv(db)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    missing_filename = await handle(
        FakeRequest(
            body={"content_base64": base64.b64encode(b"hi").decode("ascii")},
            headers=_auth_headers(env),
        ),
        env,
        f"/api/profiles/{profile_id}/documents",
        "POST",
    )
    assert missing_filename.status == 400

    missing_content = await handle(
        FakeRequest(body={"filename": "a.pdf"}, headers=_auth_headers(env)),
        env,
        f"/api/profiles/{profile_id}/documents",
        "POST",
    )
    assert missing_content.status == 400


@pytest.mark.asyncio
async def test_upload_document_400_when_payload_exceeds_max_bytes():
    db = FakeD1()
    env = FakeEnv(db)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    from neocortex.knowledge.routes import MAX_DOC_BYTES

    oversized = base64.b64encode(b"x" * (MAX_DOC_BYTES + 1)).decode("ascii")
    resp = await handle(
        FakeRequest(body={"filename": "big.pdf", "content_base64": oversized}, headers=_auth_headers(env)),
        env,
        f"/api/profiles/{profile_id}/documents",
        "POST",
    )

    assert resp.status == 400
    assert "doc_1" not in db.documents  # no partial row left behind
    assert len(db.documents) == 0


@pytest.mark.asyncio
async def test_upload_document_works_without_a_live_workflow_binding():
    """If `KNOWLEDGE_INDEX_WORKFLOW` isn't bound (e.g. not yet deployed),
    the upload still succeeds and creates a `queued` job — it just can't
    kick off a live Workflow instance for it."""
    db = FakeD1()
    env = FakeEnv(db)  # no `workflow=` kwarg -> no KNOWLEDGE_INDEX_WORKFLOW attr
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    body = {
        "filename": "contract.pdf",
        "content_base64": base64.b64encode(b"hello world").decode("ascii"),
    }
    resp = await handle(
        FakeRequest(body=body, headers=_auth_headers(env)), env, f"/api/profiles/{profile_id}/documents", "POST"
    )

    assert resp.status == 201
    payload = json.loads(resp.body)
    job_row = db.jobs[payload["job_id"]]
    assert job_row["status"] == "queued"
    assert job_row["workflow_instance_id"] == ""


# ---------------------------------------------------------------------------
# PATCH /api/documents/{id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_patch_document_replaces_content_and_reindexes():
    db = FakeD1()
    workflow = FakeWorkflowBinding()
    env = FakeEnv(db, workflow=workflow)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]
    old_key = f"knowledge/{profile_id}/doc_1/old.pdf"
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": profile_id,
        "filename": "old.pdf",
        "r2_key": old_key,
        "content_type": "application/pdf",
        "byte_size": 3,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }
    env.KNOWLEDGE.objects[old_key] = b"old"

    new_bytes = b"hello txt"
    resp = await handle(
        FakeRequest(
            body={
                "filename": "notes.txt",
                "content_base64": base64.b64encode(new_bytes).decode("ascii"),
                "content_type": "text/plain",
            },
            headers=_auth_headers(env),
        ),
        env,
        "/api/documents/doc_1",
        "PATCH",
    )

    assert resp.status == 200
    payload = json.loads(resp.body)
    doc = payload["document"]
    assert doc["filename"] == "notes.txt"
    assert doc["status"] == "pending"
    assert doc["version"] == 2
    assert doc["byte_size"] == len(new_bytes)
    new_key = f"knowledge/{profile_id}/doc_1/notes.txt"
    assert doc["r2_key"] == new_key
    assert env.KNOWLEDGE.objects[new_key] == new_bytes
    assert payload["job_id"] in db.jobs
    assert workflow.create_calls[-1] == {"params": {"document_id": "doc_1", "job_id": payload["job_id"]}}


@pytest.mark.asyncio
async def test_patch_document_moves_profile_and_copies_r2_object():
    db = FakeD1()
    env = FakeEnv(db)
    prof_a = json.loads(
        (await handle(FakeRequest(body={"name": "A"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    prof_b = json.loads(
        (await handle(FakeRequest(body={"name": "B"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    old_key = f"knowledge/{prof_a}/doc_1/file.pdf"
    payload_bytes = b"%PDF-bytes"
    env.KNOWLEDGE.objects[old_key] = payload_bytes
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": prof_a,
        "filename": "file.pdf",
        "r2_key": old_key,
        "content_type": "application/pdf",
        "byte_size": len(payload_bytes),
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    resp = await handle(
        FakeRequest(body={"profile_id": prof_b, "reindex": True}, headers=_auth_headers(env)),
        env,
        "/api/documents/doc_1",
        "PATCH",
    )

    assert resp.status == 200
    body = json.loads(resp.body)
    doc = body["document"]
    assert doc["profile_id"] == prof_b
    new_key = f"knowledge/{prof_b}/doc_1/file.pdf"
    assert doc["r2_key"] == new_key
    assert env.KNOWLEDGE.objects[new_key] == payload_bytes
    assert "job_id" in body


@pytest.mark.asyncio
async def test_patch_document_404_for_missing_document_or_profile():
    db = FakeD1()
    env = FakeEnv(db)
    prof = json.loads(
        (await handle(FakeRequest(body={"name": "A"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": prof,
        "filename": "a.pdf",
        "r2_key": "k/a",
        "content_type": "application/pdf",
        "byte_size": 1,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }
    env.KNOWLEDGE.objects["k/a"] = b"x"

    missing_doc = await handle(
        FakeRequest(body={"reindex": True}, headers=_auth_headers(env)), env, "/api/documents/nope", "PATCH"
    )
    assert missing_doc.status == 404

    bad_profile = await handle(
        FakeRequest(body={"profile_id": "prof_missing"}, headers=_auth_headers(env)), env, "/api/documents/doc_1", "PATCH"
    )
    assert bad_profile.status == 404


@pytest.mark.asyncio
async def test_patch_document_reindex_only_without_meta_change():
    db = FakeD1()
    workflow = FakeWorkflowBinding()
    env = FakeEnv(db, workflow=workflow)
    prof = json.loads(
        (await handle(FakeRequest(body={"name": "A"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    key = f"knowledge/{prof}/doc_1/a.pdf"
    env.KNOWLEDGE.objects[key] = b"data"
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": prof,
        "filename": "a.pdf",
        "r2_key": key,
        "content_type": "application/pdf",
        "byte_size": 4,
        "status": "ready",
        "version": 3,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    resp = await handle(
        FakeRequest(body={"reindex": True}, headers=_auth_headers(env)), env, "/api/documents/doc_1", "PATCH"
    )

    assert resp.status == 200
    payload = json.loads(resp.body)
    assert payload["document"]["version"] == 3
    assert payload["document"]["status"] == "ready"
    assert "job_id" in payload


@pytest.mark.asyncio
async def test_delete_document_leaves_an_unrelated_document_untouched():
    db = FakeD1()
    env = FakeEnv(db)
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": "prof_1",
        "filename": "a.pdf",
        "r2_key": "k/a",
        "content_type": "application/pdf",
        "byte_size": 10,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }
    db.documents["doc_2"] = {
        "id": "doc_2",
        "profile_id": "prof_1",
        "filename": "b.pdf",
        "r2_key": "k/b",
        "content_type": "application/pdf",
        "byte_size": 10,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    resp = await handle(FakeRequest(headers=_auth_headers(env)), env, "/api/documents/doc_1", "DELETE")

    assert resp.status == 200
    assert "doc_1" not in db.documents
    assert db.documents["doc_2"]["filename"] == "b.pdf"


@pytest.mark.asyncio
async def test_patch_profile_leaves_an_unrelated_profile_untouched():
    env = FakeEnv(FakeD1())
    first = json.loads(
        (await handle(FakeRequest(body={"name": "One"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]
    second = json.loads(
        (await handle(FakeRequest(body={"name": "Two"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]

    resp = await handle(
        FakeRequest(body={"name": "One renamed"}, headers=_auth_headers(env)),
        env,
        f"/api/profiles/{first['id']}",
        "PATCH",
    )

    assert resp.status == 200
    leftover = await handle(
        FakeRequest(headers=_auth_headers(env)), env, f"/api/profiles/{second['id']}", "GET"
    )
    assert json.loads(leftover.body)["profile"]["name"] == "Two"


@pytest.mark.asyncio
async def test_upload_document_404_before_reading_an_invalid_body():
    env = FakeEnv(FakeD1())

    resp = await handle(
        FakeRequest(body="{not json", headers=_auth_headers(env)),
        env,
        "/api/profiles/does-not-exist/documents",
        "POST",
    )

    assert resp.status == 404
    assert json.loads(resp.body) == {"ok": False, "error": "not found"}


@pytest.mark.asyncio
async def test_patch_document_404_before_reading_an_invalid_body():
    env = FakeEnv(FakeD1())

    resp = await handle(
        FakeRequest(body="{not json", headers=_auth_headers(env)),
        env,
        "/api/documents/does-not-exist",
        "PATCH",
    )

    assert resp.status == 404
    assert json.loads(resp.body) == {"ok": False, "error": "not found"}


@pytest.mark.asyncio
async def test_patch_profile_null_is_not_treated_as_absent():
    env = FakeEnv(FakeD1())
    created = json.loads(
        (
            await handle(
                FakeRequest(
                    body={"name": "Acme", "description": "keep me"},
                    headers=_auth_headers(env),
                ),
                env,
                "/api/profiles",
                "POST",
            )
        ).body
    )["profile"]

    with pytest.raises(Exception):
        await handle(
            FakeRequest(body={"description": None}, headers=_auth_headers(env)),
            env,
            f"/api/profiles/{created['id']}",
            "PATCH",
        )

    fetched = await handle(
        FakeRequest(headers=_auth_headers(env)),
        env,
        f"/api/profiles/{created['id']}",
        "GET",
    )
    assert json.loads(fetched.body)["profile"]["description"] == "keep me"


@pytest.mark.asyncio
async def test_patch_document_list_profile_id_does_not_write_r2():
    db = FakeD1()
    env = FakeEnv(db)
    prof_a = json.loads(
        (await handle(FakeRequest(body={"name": "A"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    prof_b = json.loads(
        (await handle(FakeRequest(body={"name": "B"}, headers=_auth_headers(env)), env, "/api/profiles", "POST")).body
    )["profile"]["id"]
    old_key = f"knowledge/{prof_a}/doc_1/file.pdf"
    env.KNOWLEDGE.objects[old_key] = b"%PDF-bytes"
    db.documents["doc_1"] = {
        "id": "doc_1",
        "profile_id": prof_a,
        "filename": "file.pdf",
        "r2_key": old_key,
        "content_type": "application/pdf",
        "byte_size": 10,
        "status": "ready",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }

    with pytest.raises(Exception):
        await handle(
            FakeRequest(body={"profile_id": [prof_b]}, headers=_auth_headers(env)),
            env,
            "/api/documents/doc_1",
            "PATCH",
        )

    assert list(env.KNOWLEDGE.objects) == [old_key]
    assert db.documents["doc_1"]["profile_id"] == prof_a
    assert db.documents["doc_1"]["r2_key"] == old_key
