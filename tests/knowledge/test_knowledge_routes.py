"""Dispatch-level tests for `neocortex.knowledge.routes.handle` against a
hand-written `FakeD1` — no real D1 binding, no Pyodide, no real `workers`
import (see `tests/knowledge/conftest.py` for the fake `workers.Response`
module installed for this test package only).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from neocortex.knowledge.routes import handle

_PROFILE_COLUMNS = (
    "id",
    "name",
    "description",
    "service_areas",
    "pricing",
    "hours",
    "guarantees",
    "benefits",
    "booking_rules",
    "prohibited_claims",
    "sales_tone",
    "services_json",
    "faqs_json",
    "qualification_questions_json",
    "objection_responses_json",
    "escalation_phone",
    "escalation_email",
    "website_url",
    "created_at",
    "updated_at",
)

_UPDATE_SET_COLUMNS = (
    "name",
    "description",
    "service_areas",
    "pricing",
    "hours",
    "guarantees",
    "benefits",
    "booking_rules",
    "prohibited_claims",
    "sales_tone",
    "services_json",
    "faqs_json",
    "qualification_questions_json",
    "objection_responses_json",
    "escalation_phone",
    "escalation_email",
    "website_url",
    "updated_at",
)

_DOC_COLUMNS = ("id", "profile_id", "filename", "r2_key", "content_type", "byte_size", "uploaded_at")

_ICP_COLUMNS = ("id", "profile_id", "version", "title", "prompt", "icp_json", "created_at", "updated_at")


class _FakeD1Result:
    def __init__(self, success: bool = True, results: list | None = None, meta: dict | None = None) -> None:
        self.success = success
        self.results = results if results is not None else []
        self.meta = meta or {}


class _FakeD1Stmt:
    def __init__(self, binding: "FakeD1", sql: str) -> None:
        self._binding = binding
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_FakeD1Stmt":
        self._params = params
        return self

    async def run(self) -> _FakeD1Result:
        return self._binding._run(self._sql, self._params)

    async def first(self) -> dict | None:
        return self._binding._first(self._sql, self._params)


class FakeD1:
    """Raw-binding-level fake for `env.DB` — just enough of the real D1
    binding surface (`prepare().bind().run()/.first()`) to drive the real
    `neocortex.db.d1.D1` wrapper (including its None-param guard) for every
    query `ProfilesRepo`/`DocumentsRepo`/`IcpsRepo` issue — the three repos
    `neocortex.knowledge.routes` constructs internally via `D1(env.DB)`.
    Mirrors the `_FakeD1Binding` style in `tests/jobs/test_routes.py`.
    """

    def __init__(self) -> None:
        self.profiles: dict[str, dict] = {}
        self.documents: dict[str, dict] = {}
        self.chunks: dict[str, dict] = {}
        self.icps: dict[str, dict] = {}

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self, sql)

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, f"FakeD1 received None at position {i} for SQL: {sql!r}"

    def _run(self, sql: str, params: tuple[Any, ...]) -> _FakeD1Result:
        self._assert_no_none(sql, params)
        n = " ".join(sql.split()).upper()

        if n.startswith("INSERT INTO COMPANY_PROFILES"):
            row = dict(zip(_PROFILE_COLUMNS, params))
            self.profiles[row["id"]] = row
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})
        if n.startswith("UPDATE COMPANY_PROFILES SET"):
            *set_values, profile_id = params
            self.profiles[profile_id].update(dict(zip(_UPDATE_SET_COLUMNS, set_values)))
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})
        if n.startswith("DELETE FROM COMPANY_PROFILES"):
            (profile_id,) = params
            self.profiles.pop(profile_id, None)
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})
        if n.startswith("DELETE FROM KNOWLEDGE_CHUNKS WHERE PROFILE_ID") or n.startswith(
            "DELETE FROM KNOWLEDGE_CHUNKS WHERE DOCUMENT_ID"
        ):
            key = "profile_id" if "PROFILE_ID" in n else "document_id"
            (value,) = params
            self.chunks = {cid: c for cid, c in self.chunks.items() if c[key] != value}
            return _FakeD1Result(meta={"changes": 0, "last_row_id": None})
        if n.startswith("DELETE FROM KNOWLEDGE_DOCUMENTS WHERE PROFILE_ID"):
            (profile_id,) = params
            self.documents = {d: r for d, r in self.documents.items() if r["profile_id"] != profile_id}
            return _FakeD1Result(meta={"changes": 0, "last_row_id": None})
        if n.startswith("DELETE FROM KNOWLEDGE_DOCUMENTS WHERE ID"):
            (document_id,) = params
            self.documents.pop(document_id, None)
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})
        if n.startswith("DELETE FROM ICPS"):
            (profile_id,) = params
            self.icps = {i: r for i, r in self.icps.items() if r["profile_id"] != profile_id}
            return _FakeD1Result(meta={"changes": 0, "last_row_id": None})

        if n.startswith("INSERT INTO KNOWLEDGE_DOCUMENTS"):
            row = dict(zip(_DOC_COLUMNS, params))
            row.update({"status": "pending", "version": 1, "active": 1, "error": "", "processed_at": ""})
            self.documents[row["id"]] = row
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})

        if n.startswith("INSERT INTO ICPS"):
            row = dict(zip(_ICP_COLUMNS, params))
            row["status"] = "draft"
            row["approved_at"] = ""
            self.icps[row["id"]] = row
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})
        if n.startswith("UPDATE ICPS SET STATUS"):
            status, approved_at, updated_at, icp_id = params
            row = self.icps[icp_id]
            row["status"] = status
            row["approved_at"] = approved_at
            row["updated_at"] = updated_at
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})

        # SELECT queries issued via `D1.all()` also go through `stmt.run()`
        # (see `neocortex.db.d1.D1.all`), so they're handled here too, not in
        # `_first`.
        if n.startswith("SELECT * FROM COMPANY_PROFILES ORDER BY UPDATED_AT"):
            results = sorted(
                (dict(r) for r in self.profiles.values()), key=lambda r: r["updated_at"], reverse=True
            )
            return _FakeD1Result(results=results)
        if n.startswith("SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE PROFILE_ID"):
            (profile_id,) = params
            results = sorted(
                (dict(r) for r in self.documents.values() if r["profile_id"] == profile_id),
                key=lambda r: r["uploaded_at"],
                reverse=True,
            )
            return _FakeD1Result(results=results)
        if n.startswith("SELECT * FROM ICPS WHERE PROFILE_ID"):
            (profile_id,) = params
            results = sorted(
                (dict(r) for r in self.icps.values() if r["profile_id"] == profile_id),
                key=lambda r: (r["version"], r["updated_at"]),
                reverse=True,
            )
            return _FakeD1Result(results=results)
        if n.startswith("SELECT * FROM ICPS ORDER BY UPDATED_AT"):
            results = sorted((dict(r) for r in self.icps.values()), key=lambda r: r["updated_at"], reverse=True)
            return _FakeD1Result(results=results)

        raise NotImplementedError(f"FakeD1._run doesn't know how to handle: {sql!r}")

    def _first(self, sql: str, params: tuple[Any, ...]) -> dict | None:
        self._assert_no_none(sql, params)
        n = " ".join(sql.split()).upper()

        if n.startswith("SELECT * FROM COMPANY_PROFILES WHERE ID"):
            (profile_id,) = params
            row = self.profiles.get(profile_id)
            return dict(row) if row else None
        if n.startswith("SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE ID"):
            (document_id,) = params
            row = self.documents.get(document_id)
            return dict(row) if row else None
        if n.startswith("SELECT * FROM ICPS WHERE ID"):
            (icp_id,) = params
            row = self.icps.get(icp_id)
            return dict(row) if row else None
        if n.startswith("SELECT MAX(VERSION) AS MAX_V FROM ICPS WHERE PROFILE_ID"):
            (profile_id,) = params
            versions = [r["version"] for r in self.icps.values() if r["profile_id"] == profile_id]
            return {"max_v": max(versions) if versions else None}

        raise NotImplementedError(f"FakeD1._first doesn't know how to handle: {sql!r}")


class FakeEnv:
    def __init__(self, db: FakeD1) -> None:
        self.DB = db


class FakeRequest:
    """Stand-in for `workers.Request` — just enough surface for
    `neocortex.knowledge.routes` (`.json()`, `.url`)."""

    def __init__(self, url: str = "https://worker.example/api", body: Any = None) -> None:
        self.url = url
        self._body = body

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body


@pytest.mark.asyncio
async def test_unrecognized_path_falls_through_to_none():
    env = FakeEnv(FakeD1())
    assert await handle(FakeRequest(), env, "/api/not-ours", "GET") is None
    assert await handle(FakeRequest(), env, "/api/icps/generate", "POST") is None
    assert await handle(FakeRequest(), env, "/api/profiles/prof_1/search", "POST") is None


@pytest.mark.asyncio
async def test_create_and_list_profiles():
    env = FakeEnv(FakeD1())

    create_resp = await handle(
        FakeRequest(body={"name": "Acme"}), env, "/api/profiles", "POST"
    )
    assert create_resp.status == 201
    created = json.loads(create_resp.body)["profile"]
    assert created["name"] == "Acme"

    list_resp = await handle(FakeRequest(), env, "/api/profiles", "GET")
    assert list_resp.status == 200
    body = json.loads(list_resp.body)
    assert body["ok"] is True
    assert len(body["profiles"]) == 1


@pytest.mark.asyncio
async def test_create_profile_requires_name():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(body={}), env, "/api/profiles", "POST")

    assert resp.status == 400


@pytest.mark.asyncio
async def test_get_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(), env, "/api/profiles/does-not-exist", "GET")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_get_update_delete_profile_round_trip():
    env = FakeEnv(FakeD1())
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}), env, "/api/profiles", "POST")).body
    )["profile"]
    profile_id = created["id"]

    get_resp = await handle(FakeRequest(), env, f"/api/profiles/{profile_id}", "GET")
    assert get_resp.status == 200
    assert json.loads(get_resp.body)["profile"]["id"] == profile_id

    patch_resp = await handle(
        FakeRequest(body={"name": "Acme Renamed"}), env, f"/api/profiles/{profile_id}", "PATCH"
    )
    assert patch_resp.status == 200
    assert json.loads(patch_resp.body)["profile"]["name"] == "Acme Renamed"

    delete_resp = await handle(FakeRequest(), env, f"/api/profiles/{profile_id}", "DELETE")
    assert delete_resp.status == 200
    assert json.loads(delete_resp.body) == {"ok": True}

    missing_resp = await handle(FakeRequest(), env, f"/api/profiles/{profile_id}", "GET")
    assert missing_resp.status == 404


@pytest.mark.asyncio
async def test_patch_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(body={"name": "x"}), env, "/api/profiles/does-not-exist", "PATCH")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_delete_profile_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(), env, "/api/profiles/does-not-exist", "DELETE")

    assert resp.status == 404


@pytest.mark.asyncio
async def test_list_documents_for_profile():
    db = FakeD1()
    env = FakeEnv(db)
    created = json.loads(
        (await handle(FakeRequest(body={"name": "Acme"}), env, "/api/profiles", "POST")).body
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

    resp = await handle(FakeRequest(), env, f"/api/profiles/{created['id']}/documents", "GET")

    assert resp.status == 200
    docs = json.loads(resp.body)["documents"]
    assert len(docs) == 1
    assert docs[0]["id"] == "doc_1"


@pytest.mark.asyncio
async def test_delete_document_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(), env, "/api/documents/does-not-exist", "DELETE")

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

    resp = await handle(FakeRequest(), env, "/api/documents/doc_1", "DELETE")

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

    resp = await handle(FakeRequest(url="https://worker.example/api/icps"), env, "/api/icps", "GET")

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
        FakeRequest(url="https://worker.example/api/icps?profile_id=prof_1"), env, "/api/icps", "GET"
    )

    assert resp.status == 200
    icps = json.loads(resp.body)["icps"]
    assert [i["id"] for i in icps] == ["icp_1"]


@pytest.mark.asyncio
async def test_get_icp_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(FakeRequest(), env, "/api/icps/does-not-exist", "GET")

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

    resp = await handle(FakeRequest(), env, "/api/icps/icp_1", "GET")

    assert resp.status == 200
    assert json.loads(resp.body)["icp"]["icp"] == {"call_opener": "hi"}


@pytest.mark.asyncio
async def test_set_icp_status_404_when_missing():
    env = FakeEnv(FakeD1())

    resp = await handle(
        FakeRequest(body={"status": "approved"}), env, "/api/icps/does-not-exist/status", "POST"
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
        FakeRequest(body={"status": "not-a-real-status"}), env, "/api/icps/icp_1/status", "POST"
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
        FakeRequest(body={"status": "approved"}), env, "/api/icps/icp_1/status", "POST"
    )

    assert resp.status == 200
    body = json.loads(resp.body)
    assert body["icp"]["status"] == "approved"
    assert body["icp"]["approved_at"] != ""
