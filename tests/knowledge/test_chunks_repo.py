"""Tests for `neocortex.db.repos.chunks.ChunksRepo` against a hand-written
`FakeD1` — no real D1 binding, no Pyodide, no `workers`/`js` imports. See
`tests/knowledge/test_profiles_repo.py` for the shared rationale behind this
style.
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.db.repos.chunks import ChunksRepo


class FakeD1:
    """Minimal in-memory stand-in for `neocortex.db.d1.D1`.

    Also tracks `knowledge_documents` rows (as plain dicts) so
    `list_for_profile`'s join against `active`/`status` can be exercised
    without a real database.
    """

    def __init__(self) -> None:
        self.chunks: dict[str, dict] = {}
        self.documents: dict[str, dict] = {}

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

        if normalized.startswith("DELETE FROM KNOWLEDGE_CHUNKS WHERE DOCUMENT_ID"):
            (document_id,) = params
            self.chunks = {
                cid: c for cid, c in self.chunks.items() if c["document_id"] != document_id
            }
            return {"changes": 0, "last_row_id": None}

        if normalized.startswith("INSERT INTO KNOWLEDGE_CHUNKS"):
            chunk_id, document_id, profile_id, chunk_index, text, created_at = params
            self.chunks[chunk_id] = {
                "id": chunk_id,
                "document_id": document_id,
                "profile_id": profile_id,
                "chunk_index": chunk_index,
                "text": text,
                "created_at": created_at,
            }
            return {"changes": 1, "last_row_id": None}

        raise NotImplementedError(f"FakeD1.run doesn't know how to handle: {sql!r}")

    async def first(self, sql: str, *params: Any) -> dict | None:
        raise NotImplementedError("ChunksRepo never calls db.first()")

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        normalized = " ".join(sql.split()).upper()
        if "FROM KNOWLEDGE_CHUNKS C" in normalized and "JOIN KNOWLEDGE_DOCUMENTS D" in normalized:
            (profile_id,) = params
            results = []
            for chunk in self.chunks.values():
                if chunk["profile_id"] != profile_id:
                    continue
                doc = self.documents.get(chunk["document_id"])
                if not doc or doc.get("active") != 1 or doc.get("status") != "ready":
                    continue
                results.append(
                    {"id": chunk["id"], "text": chunk["text"], "document_id": chunk["document_id"]}
                )
            return results
        raise NotImplementedError(f"FakeD1.all doesn't know how to handle: {sql!r}")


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
