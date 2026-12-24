"""Tests for `neocortex.db.repos.documents.DocumentsRepo` against a
hand-written `FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js`
imports. See `tests/knowledge/test_profiles_repo.py` for the shared
rationale behind this style.
"""

from __future__ import annotations

from typing import Any

import pytest

from sqlite_fakes import DocumentRepoDb as FakeD1

from neocortex.db.repos.documents import DocumentsRepo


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
    other = await repo.create(profile_id="prof_1", filename="b.pdf", r2_key="k/b")
    db.chunks.append({"id": "chk_gone", "document_id": created["id"]})
    db.chunks.append({"id": "chk_keep", "document_id": other["id"]})

    await repo.delete(created["id"])

    assert await repo.get(created["id"]) is None
    remaining = {row[0] for row in db._conn.execute("SELECT id FROM knowledge_chunks")}
    assert remaining == {"chk_keep"}
    leftover = await repo.get(other["id"])
    assert leftover is not None
    assert leftover["filename"] == "b.pdf"


@pytest.mark.asyncio
async def test_update_meta_content_replace_resets_status_and_bumps_version():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(
        profile_id="prof_1", filename="a.pdf", r2_key="k/a", byte_size=10
    )
    await repo.update_status(created["id"], status="ready", error="old", processed_at="t")

    updated = await repo.update_meta(
        created["id"],
        content_type="text/plain",
        byte_size=20,
        r2_key="k/a-new",
    )

    assert updated is not None
    assert updated["status"] == "pending"
    assert updated["error"] == ""
    assert updated["version"] == 2
    assert updated["byte_size"] == 20
    assert updated["content_type"] == "text/plain"
    assert updated["r2_key"] == "k/a-new"


@pytest.mark.asyncio
async def test_update_meta_filename_only_leaves_status_and_version():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    await repo.update_status(created["id"], status="ready")

    updated = await repo.update_meta(created["id"], filename="renamed.pdf", r2_key="k/renamed")

    assert updated is not None
    assert updated["filename"] == "renamed.pdf"
    assert updated["status"] == "ready"
    assert updated["version"] == 1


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


@pytest.mark.asyncio
async def test_update_status_leaves_an_unrelated_document_untouched():
    db = FakeD1()
    repo = DocumentsRepo(db)
    first = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    second = await repo.create(profile_id="prof_1", filename="b.pdf", r2_key="k/b")

    await repo.update_status(first["id"], status="ready")

    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["status"] == "pending"
    assert leftover["filename"] == "b.pdf"


@pytest.mark.asyncio
async def test_delete_leaves_an_unrelated_document_untouched():
    db = FakeD1()
    repo = DocumentsRepo(db)
    first = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    second = await repo.create(profile_id="prof_1", filename="b.pdf", r2_key="k/b")
    db.chunks.append({"id": "chk_keep", "document_id": second["id"]})

    await repo.delete(first["id"])

    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["filename"] == "b.pdf"
    assert db._conn.execute(
        "SELECT id FROM knowledge_chunks WHERE id = 'chk_keep'"
    ).fetchone()


@pytest.mark.asyncio
async def test_set_r2_key_leaves_an_unrelated_document_untouched():
    db = FakeD1()
    repo = DocumentsRepo(db)
    first = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    second = await repo.create(profile_id="prof_1", filename="b.pdf", r2_key="k/b")

    await repo.set_r2_key(first["id"], "k/a-new")

    assert (await repo.get(first["id"]))["r2_key"] == "k/a-new"
    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["r2_key"] == "k/b"


@pytest.mark.asyncio
async def test_list_orders_newest_uploaded_at_first():
    db = FakeD1()
    repo = DocumentsRepo(db)
    older = await repo.create(profile_id="prof_a", filename="old.pdf", r2_key="k/old")
    newer = await repo.create(profile_id="prof_a", filename="new.pdf", r2_key="k/new")
    db._conn.execute(
        "UPDATE knowledge_documents SET uploaded_at = ? WHERE id = ?",
        ("2026-01-01T00:00:00+00:00", older["id"]),
    )
    db._conn.execute(
        "UPDATE knowledge_documents SET uploaded_at = ? WHERE id = ?",
        ("2026-01-02T00:00:00+00:00", newer["id"]),
    )

    listed = await repo.list("prof_a")

    assert [d["id"] for d in listed] == [newer["id"], older["id"]]


@pytest.mark.asyncio
async def test_list_active_ready_orders_newest_uploaded_at_first():
    db = FakeD1()
    repo = DocumentsRepo(db)
    older = await repo.create(profile_id="prof_1", filename="old.pdf", r2_key="k/old")
    newer = await repo.create(profile_id="prof_1", filename="new.pdf", r2_key="k/new")
    await repo.update_status(older["id"], status="ready")
    await repo.update_status(newer["id"], status="ready")
    db._conn.execute(
        "UPDATE knowledge_documents SET uploaded_at = ? WHERE id = ?",
        ("2026-01-01T00:00:00+00:00", older["id"]),
    )
    db._conn.execute(
        "UPDATE knowledge_documents SET uploaded_at = ? WHERE id = ?",
        ("2026-01-02T00:00:00+00:00", newer["id"]),
    )

    listed = await repo.list_active_ready("prof_1")

    assert [d["id"] for d in listed] == [newer["id"], older["id"]]


@pytest.mark.asyncio
async def test_get_does_not_treat_a_list_or_object_as_an_id():
    db = FakeD1()
    repo = DocumentsRepo(db)
    created = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")

    for probe in ([created["id"]], {"id": created["id"]}):
        try:
            found = await repo.get(probe)
        except Exception:
            found = None
        assert found is None


@pytest.mark.asyncio
async def test_update_meta_leaves_an_unrelated_document_untouched():
    db = FakeD1()
    repo = DocumentsRepo(db)
    first = await repo.create(profile_id="prof_1", filename="a.pdf", r2_key="k/a")
    second = await repo.create(profile_id="prof_1", filename="b.pdf", r2_key="k/b")

    await repo.update_meta(first["id"], filename="renamed.pdf")

    leftover = await repo.get(second["id"])
    assert leftover is not None
    assert leftover["filename"] == "b.pdf"
