"""Tests for `neocortex.db.repos.documents.DocumentsRepo` against a
hand-written `FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js`
imports. See `tests/knowledge/test_profiles_repo.py` for the shared
rationale behind this style.
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.db.repos.documents import DocumentsRepo

_DOC_COLUMNS = (
    "id",
    "profile_id",
    "filename",
    "r2_key",
    "content_type",
    "byte_size",
    "uploaded_at",
)


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.chunks: list[dict] = []

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, (
                f"FakeD1 received None at position {i} for SQL: {sql!r} — "
                "this would raise D1Error against the real D1 binding "
                "(see neocortex.db.d1 module docstring)."
            )

    async def run(self, sql: str, *params: Any) -> dict:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()

        if normalized.startswith("INSERT INTO KNOWLEDGE_DOCUMENTS"):
            row = dict(zip(_DOC_COLUMNS, params))
            row.update(
                {
                    "status": "pending",
                    "version": 1,
                    "active": 1,
                    "error": "",
                    "processed_at": "",
                }
            )
            self.rows[row["id"]] = row
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE KNOWLEDGE_DOCUMENTS SET STATUS"):
            status, error, processed_at, document_id = params
            row = self.rows[document_id]
            row["status"] = status
            row["error"] = error
            row["processed_at"] = processed_at
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("UPDATE KNOWLEDGE_DOCUMENTS SET ACTIVE"):
            active, document_id = params
            self.rows[document_id]["active"] = active
            return {"changes": 1, "last_row_id": None}

        if normalized.startswith("DELETE FROM KNOWLEDGE_CHUNKS"):
            (document_id,) = params
            self.chunks = [c for c in self.chunks if c["document_id"] != document_id]
            return {"changes": 0, "last_row_id": None}

        if normalized.startswith("DELETE FROM KNOWLEDGE_DOCUMENTS"):
            (document_id,) = params
            self.rows.pop(document_id, None)
            return {"changes": 1, "last_row_id": None}

        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE ID"):
            (document_id,) = params
            row = self.rows.get(document_id)
            return dict(row) if row else None
        raise NotImplementedError(f"FakeD1.first doesn't know how to handle: {sql!r}")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith(
            "SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE PROFILE_ID = ? AND ACTIVE = 1 AND STATUS = 'READY'"
        ):
            (profile_id,) = params
            return sorted(
                (
                    dict(r)
                    for r in self.rows.values()
                    if r["profile_id"] == profile_id
                    and r["active"] == 1
                    and r["status"] == "ready"
                ),
                key=lambda r: r["uploaded_at"],
                reverse=True,
            )
        if normalized.startswith("SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE PROFILE_ID"):
            (profile_id,) = params
            return sorted(
                (dict(r) for r in self.rows.values() if r["profile_id"] == profile_id),
                key=lambda r: r["uploaded_at"],
                reverse=True,
            )
        raise NotImplementedError(f"FakeD1.all doesn't know how to handle: {sql!r}")


@pytest.mark.asyncio
async def test_create_inserts_a_well_formed_row_with_defaults():
    db = FakeD1()
    repo = DocumentsRepo(db)

    created = await repo.create(
        profile_id="prof_1", filename="brochure.pdf", r2_key="knowledge/prof_1/doc.pdf"
    )

    assert created["id"].startswith("doc_")
    assert created["profile_id"] == "prof_1"
    assert created["status"] == "pending"
    assert created["version"] == 1
    assert created["active"] == 1
    assert created["error"] == ""
    assert created["processed_at"] == ""
    assert created["content_type"] == "application/pdf"
    assert created["byte_size"] == 0


@pytest.mark.asyncio
async def test_get_returns_none_for_unknown_document():
    db = FakeD1()
    repo = DocumentsRepo(db)

    assert await repo.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_list_filters_by_profile_newest_first():
    db = FakeD1()
    repo = DocumentsRepo(db)
    await repo.create(profile_id="prof_a", filename="a.pdf", r2_key="k/a")
    await repo.create(profile_id="prof_b", filename="b.pdf", r2_key="k/b")

    listed = await repo.list("prof_a")

    assert len(listed) == 1
    assert listed[0]["filename"] == "a.pdf"


@pytest.mark.asyncio
async def test_update_status_sets_status_error_and_processed_at():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")

    await repo.update_status(created["id"], status="ready", processed_at="2026-01-01T00:00:00+00:00")
    doc = await repo.get(created["id"])
    assert doc["status"] == "ready"
    assert doc["error"] == ""
    assert doc["processed_at"] == "2026-01-01T00:00:00+00:00"

    await repo.update_status(created["id"], status="error", error="parse failed")
    doc = await repo.get(created["id"])
    assert doc["status"] == "error"
    assert doc["error"] == "parse failed"
    # processed_at defaults to "" when not given — never None.
    assert doc["processed_at"] == ""


@pytest.mark.asyncio
async def test_set_active_toggles_the_flag():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")

    await repo.set_active(created["id"], False)
    assert (await repo.get(created["id"]))["active"] == 0

    await repo.set_active(created["id"], True)
    assert (await repo.get(created["id"]))["active"] == 1


@pytest.mark.asyncio
async def test_delete_removes_document_and_its_chunks():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    db.chunks.append({"document_id": created["id"]})

    await repo.delete(created["id"])

    assert await repo.get(created["id"]) is None
    assert db.chunks == []


@pytest.mark.asyncio
async def test_list_active_ready_only_returns_active_and_ready_documents():
    db = FakeD1()
    repo = DocumentsRepo(db)
    ready = await repo.create(profile_id="prof_1", filename="ready.pdf", r2_key="k/ready")
    pending = await repo.create(profile_id="prof_1", filename="pending.pdf", r2_key="k/pending")
    inactive = await repo.create(profile_id="prof_1", filename="inactive.pdf", r2_key="k/inactive")

    await repo.update_status(ready["id"], status="ready")
    await repo.update_status(inactive["id"], status="ready")
    await repo.set_active(inactive["id"], False)
    # `pending` stays in its default 'pending' status.

    results = await repo.list_active_ready("prof_1")

    assert [d["id"] for d in results] == [ready["id"]]
