"""Tests for `neocortex.db.repos.chunks.ChunksRepo` against a hand-written
`FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js` imports. See
`tests/knowledge/test_profiles_repo.py` for the shared rationale behind this
style.
"""

from __future__ import annotations

from typing import Any

import pytest

from sqlite_fakes import ChunkRepoDb as FakeD1

from neocortex.db.repos.chunks import ChunksRepo


@pytest.mark.asyncio
async def test_replace_for_document_inserts_in_order_and_returns_ids_in_order():
    db = FakeD1()
    repo = ChunksRepo(db)

    ids = await repo.replace_for_document("doc_1", "prof_1", ["chunk a", "chunk b", "chunk c"])

    assert len(ids) == 3
    assert len(set(ids)) == 3  # all unique
    for chunk_id in ids:
        assert chunk_id.startswith("chk_")
    ordered_texts = [db.chunks[cid]["text"] for cid in ids]
    assert ordered_texts == ["chunk a", "chunk b", "chunk c"]
    ordered_indexes = [db.chunks[cid]["chunk_index"] for cid in ids]
    assert ordered_indexes == [0, 1, 2]


@pytest.mark.asyncio
async def test_replace_for_document_deletes_existing_chunks_first():
    db = FakeD1()
    repo = ChunksRepo(db)

    first_ids = await repo.replace_for_document("doc_1", "prof_1", ["old chunk"])
    second_ids = await repo.replace_for_document("doc_1", "prof_1", ["new chunk a", "new chunk b"])

    assert first_ids[0] not in db.chunks
    assert len(db.chunks) == 2
    assert [db.chunks[cid]["text"] for cid in second_ids] == ["new chunk a", "new chunk b"]


@pytest.mark.asyncio
async def test_replace_for_document_with_empty_list_clears_chunks():
    db = FakeD1()
    repo = ChunksRepo(db)
    await repo.replace_for_document("doc_1", "prof_1", ["a chunk"])

    ids = await repo.replace_for_document("doc_1", "prof_1", [])

    assert ids == []
    assert db.chunks == {}


@pytest.mark.asyncio
async def test_list_for_profile_only_returns_chunks_of_active_ready_documents():
    db = FakeD1()
    repo = ChunksRepo(db)
    db.documents["doc_ready"] = {"active": 1, "status": "ready"}
    db.documents["doc_pending"] = {"active": 1, "status": "pending"}
    db.documents["doc_inactive"] = {"active": 0, "status": "ready"}

    await repo.replace_for_document("doc_ready", "prof_1", ["ready text"])
    await repo.replace_for_document("doc_pending", "prof_1", ["pending text"])
    await repo.replace_for_document("doc_inactive", "prof_1", ["inactive text"])

    results = await repo.list_for_profile("prof_1")

    assert len(results) == 1
    assert results[0]["text"] == "ready text"
    assert results[0]["document_id"] == "doc_ready"
    assert set(results[0].keys()) >= {"id", "text", "document_id"}


@pytest.mark.asyncio
async def test_list_for_profile_excludes_other_profiles():
    db = FakeD1()
    repo = ChunksRepo(db)
    db.documents["doc_1"] = {"active": 1, "status": "ready"}

    await repo.replace_for_document("doc_1", "prof_other", ["other profile text"])

    results = await repo.list_for_profile("prof_1")

    assert results == []


@pytest.mark.asyncio
async def test_replace_for_document_leaves_an_unrelated_document_chunks_untouched():
    db = FakeD1()
    repo = ChunksRepo(db)
    first_ids = await repo.replace_for_document("doc_1", "prof_1", ["keep me"])
    await repo.replace_for_document("doc_2", "prof_1", ["other"])

    await repo.replace_for_document("doc_2", "prof_1", ["replaced"])

    assert first_ids[0] in db.chunks
    assert db.chunks[first_ids[0]]["text"] == "keep me"


@pytest.mark.asyncio
async def test_replace_for_document_inserts_more_than_one_batch_in_order():
    db = FakeD1()
    repo = ChunksRepo(db)
    texts = [f"chunk-{i:02d}-" + ("x" * 20) for i in range(33)]
    inserts: list[str] = []

    def _trace(sql: str) -> None:
        if "INSERT INTO knowledge_chunks" in sql:
            inserts.append(sql)

    db._conn.set_trace_callback(_trace)
    ids = await repo.replace_for_document("doc_1", "prof_1", texts)
    db._conn.set_trace_callback(None)

    assert len(ids) == 33
    assert [db.chunks[cid]["text"] for cid in ids] == texts
    assert [db.chunks[cid]["chunk_index"] for cid in ids] == list(range(33))
    # 16 rows x 6 columns = 96 bound parameters, so 33 rows take 3 statements.
    assert len(inserts) == 3
    for sql in inserts:
        assert sql.count("?") <= 96
