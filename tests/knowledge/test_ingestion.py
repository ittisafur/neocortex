"""Tests for `neocortex.knowledge.ingestion`.

`chunk_text`/`document_object_key` are pure functions — tested directly,
no fakes needed. `process_document` needs a fake `env` (`FakeEnv` below)
exposing fake `DB`/`KNOWLEDGE`/`AI`/`VECTORIZE` bindings — no real
Cloudflare/Pyodide runtime, per `tests/knowledge/conftest.py`'s fake
`workers` module (adds `Blob` alongside `Response` for this file's needs).
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.knowledge.ingestion import (
    chunk_text,
    document_object_key,
    process_document,
)

# ---------------------------------------------------------------------------
# chunk_text
# ---------------------------------------------------------------------------


def test_chunk_text_filters_out_short_chunks():
    # Entirely short input (<= 40 chars after strip) is filtered out.
    assert chunk_text("short text") == []


def test_chunk_text_collapses_whitespace():
    raw = "word1   \n\n  word2\tword3  " + ("x" * 60)
    [chunk] = chunk_text(raw)
    assert "  " not in chunk
    assert "\n" not in chunk
    assert "\t" not in chunk
    assert chunk.startswith("word1 word2 word3 ")


def test_chunk_text_overlap_behavior():
    # size=50, overlap=10 -> step of 40. With text of length 100, raw
    # (pre-filter) windows start at 0, 40, 80: slices of length 50, 50, 20.
    # The 20-char tail slice is dropped by the `len(c.strip()) > 40` filter,
    # leaving two overlapping 50-char chunks that share a 10-char overlap.
    text = "a" * 100
    chunks = chunk_text(text, size=50, overlap=10)
    assert len(chunks) == 2
    assert chunks[0] == text[0:50]
    assert chunks[1] == text[40:90]


def test_chunk_text_overlap_filters_tail_chunk_shorter_than_41():
    text = "a" * 100
    chunks = chunk_text(text, size=50, overlap=10)
    # the last 20-char slice must have been dropped by the >40 filter
    assert all(len(c.strip()) > 40 for c in chunks)


def test_chunk_text_empty_input_returns_empty_list():
    assert chunk_text("") == []
    assert chunk_text("   \n\t  ") == []


def test_chunk_text_default_size_and_overlap_produce_overlapping_windows():
    text = "y" * 2000
    chunks = chunk_text(text)
    assert len(chunks) > 1
    # default size=800, overlap=120 -> step 680
    assert chunks[0] == text[0:800]
    assert chunks[1] == text[680:1480]


# ---------------------------------------------------------------------------
# document_object_key
# ---------------------------------------------------------------------------


def test_document_object_key_sanitizes_unsafe_characters():
    key = document_object_key("prof_1", "doc_1", "my file (final)!.pdf")
    assert key == "knowledge/prof_1/doc_1/my_file_final_.pdf"


def test_document_object_key_strips_leading_dots():
    key = document_object_key("prof_1", "doc_1", "...hidden.pdf")
    assert key == "knowledge/prof_1/doc_1/hidden.pdf"


def test_document_object_key_defaults_when_sanitization_empties_filename():
    key = document_object_key("prof_1", "doc_1", "...")
    assert key == "knowledge/prof_1/doc_1/document.txt"


def test_document_object_key_keeps_already_safe_filename():
    key = document_object_key("prof_1", "doc_1", "contract.pdf")
    assert key == "knowledge/prof_1/doc_1/contract.pdf"


# ---------------------------------------------------------------------------
# process_document — fake env
# ---------------------------------------------------------------------------


class _FakeD1Result:
    def __init__(self, success: bool = True, results: list | None = None, meta: dict | None = None) -> None:
        self.success = success
        self.results = results if results is not None else []
        self.meta = meta or {}


class _FakeD1Stmt:
    def __init__(self, binding: "FakeD1Binding", sql: str) -> None:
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


class FakeD1Binding:
    """Raw-binding-level fake for `env.DB`, just enough for the exact
    `DocumentsRepo`/`ChunksRepo` queries `process_document` issues."""

    def __init__(self, document: dict) -> None:
        self.documents: dict[str, dict] = {document["id"]: dict(document)}
        self.chunks: dict[str, dict] = {}
        self._chunk_seq = 0

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self, sql)

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, f"None bound at position {i} for SQL: {sql!r}"

    def _run(self, sql: str, params: tuple[Any, ...]) -> _FakeD1Result:
        self._assert_no_none(sql, params)
        n = " ".join(sql.split()).upper()

        if n.startswith("UPDATE KNOWLEDGE_DOCUMENTS SET STATUS"):
            status, error, processed_at, document_id = params
            row = self.documents[document_id]
            row["status"] = status
            row["error"] = error
            row["processed_at"] = processed_at
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})

        if n.startswith("DELETE FROM KNOWLEDGE_CHUNKS WHERE DOCUMENT_ID"):
            (document_id,) = params
            self.chunks = {cid: c for cid, c in self.chunks.items() if c["document_id"] != document_id}
            return _FakeD1Result(meta={"changes": 0, "last_row_id": None})

        if n.startswith("INSERT INTO KNOWLEDGE_CHUNKS"):
            chunk_id, document_id, profile_id, chunk_index, text, created_at = params
            self.chunks[chunk_id] = {
                "id": chunk_id,
                "document_id": document_id,
                "profile_id": profile_id,
                "chunk_index": chunk_index,
                "text": text,
                "created_at": created_at,
            }
            return _FakeD1Result(meta={"changes": 1, "last_row_id": None})

        raise NotImplementedError(f"FakeD1Binding._run doesn't know how to handle: {sql!r}")

    def _first(self, sql: str, params: tuple[Any, ...]) -> dict | None:
        self._assert_no_none(sql, params)
        n = " ".join(sql.split()).upper()
        if n.startswith("SELECT * FROM KNOWLEDGE_DOCUMENTS WHERE ID"):
            (document_id,) = params
            row = self.documents.get(document_id)
            return dict(row) if row else None
        raise NotImplementedError(f"FakeD1Binding._first doesn't know how to handle: {sql!r}")


class FakeR2Blob:
    """Fake for what a real `workers.Blob` (converted from a JS `Blob`
    returned by `R2ObjectBody.blob()`) would expose — just `.bytes()`."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    async def bytes(self) -> bytes:
        return self._data


class FakeR2Object:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def blob(self) -> FakeR2Blob:
        return FakeR2Blob(self._data)


class FakeR2Bucket:
    def __init__(self) -> None:
        self.objects: dict[str, FakeR2Object] = {}

    async def get(self, key: str) -> FakeR2Object | None:
        return self.objects.get(key)


class FakeAI:
    def __init__(self, markdown_result: Any = None, raise_on_to_markdown: Exception | None = None) -> None:
        self._markdown_result = markdown_result
        self._raise_on_to_markdown = raise_on_to_markdown
        self.run_calls: list[tuple[str, dict]] = []

    async def toMarkdown(self, file_arg: dict, options: dict) -> Any:
        if self._raise_on_to_markdown:
            raise self._raise_on_to_markdown
        return self._markdown_result

    async def run(self, model: str, args: dict) -> dict:
        self.run_calls.append((model, args))
        texts = args.get("text", [])
        return {"data": [[0.1, 0.2, 0.3] for _ in texts]}


class FakeVectorize:
    def __init__(self, raise_on_upsert: Exception | None = None) -> None:
        self._raise_on_upsert = raise_on_upsert
        self.upserted: list[list[dict]] = []

    async def upsert(self, vectors: list[dict]) -> None:
        if self._raise_on_upsert:
            raise self._raise_on_upsert
        self.upserted.append(vectors)


class FakeEnv:
    def __init__(self, db: FakeD1Binding, r2: FakeR2Bucket, ai: FakeAI, vectorize: FakeVectorize | None = None) -> None:
        self.DB = db
        self.KNOWLEDGE = r2
        self.AI = ai
        if vectorize is not None:
            self.VECTORIZE = vectorize


def _base_document(**overrides) -> dict:
    doc = {
        "id": "doc_1",
        "profile_id": "prof_1",
        "filename": "contract.pdf",
        "r2_key": "knowledge/prof_1/doc_1/contract.pdf",
        "content_type": "application/pdf",
        "byte_size": 100,
        "status": "pending",
        "version": 1,
        "active": 1,
        "error": "",
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "processed_at": "",
    }
    doc.update(overrides)
    return doc


_LONG_TEXT = "This is extracted document text that is long enough to survive the 40-character chunk filter easily. " * 3


@pytest.mark.asyncio
async def test_process_document_happy_path_marks_ready():
    doc = _base_document()
    db = FakeD1Binding(doc)
    r2 = FakeR2Bucket()
    r2.objects[doc["r2_key"]] = FakeR2Object(b"%PDF-1.4 fake bytes")
    ai = FakeAI(markdown_result={"format": "text", "data": _LONG_TEXT})
    vectorize = FakeVectorize()
    env = FakeEnv(db, r2, ai, vectorize)

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "ready"
    assert db.documents["doc_1"]["error"] == ""
    assert db.documents["doc_1"]["processed_at"] != ""
    assert len(db.chunks) > 0
    assert len(vectorize.upserted) == 1


@pytest.mark.asyncio
async def test_process_document_missing_document_returns_without_error():
    db = FakeD1Binding(_base_document())
    env = FakeEnv(db, FakeR2Bucket(), FakeAI())

    # Should simply return — no exception, no row mutation for an unknown id.
    await process_document(env, "doc_does_not_exist")

    assert db.documents["doc_1"]["status"] == "pending"


@pytest.mark.asyncio
async def test_process_document_missing_r2_object_marks_error():
    doc = _base_document()
    db = FakeD1Binding(doc)
    env = FakeEnv(db, FakeR2Bucket(), FakeAI())  # r2 bucket has no objects

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "error"
    assert db.documents["doc_1"]["error"] == "Document missing from R2"


@pytest.mark.asyncio
async def test_process_document_extraction_failure_marks_error():
    doc = _base_document()
    db = FakeD1Binding(doc)
    r2 = FakeR2Bucket()
    r2.objects[doc["r2_key"]] = FakeR2Object(b"garbage")
    ai = FakeAI(raise_on_to_markdown=RuntimeError("boom"))
    env = FakeEnv(db, r2, ai)

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "error"
    assert "boom" in db.documents["doc_1"]["error"]


@pytest.mark.asyncio
async def test_process_document_empty_chunks_after_extraction_marks_error():
    doc = _base_document()
    db = FakeD1Binding(doc)
    r2 = FakeR2Bucket()
    r2.objects[doc["r2_key"]] = FakeR2Object(b"short")
    ai = FakeAI(markdown_result={"format": "text", "data": "too short"})
    env = FakeEnv(db, r2, ai)

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "error"
    assert db.documents["doc_1"]["error"] == "No extractable text"


@pytest.mark.asyncio
async def test_process_document_vectorize_upsert_failure_still_reaches_ready():
    doc = _base_document()
    db = FakeD1Binding(doc)
    r2 = FakeR2Bucket()
    r2.objects[doc["r2_key"]] = FakeR2Object(b"%PDF-1.4 fake bytes")
    ai = FakeAI(markdown_result={"format": "text", "data": _LONG_TEXT})
    vectorize = FakeVectorize(raise_on_upsert=RuntimeError("vectorize is down"))
    env = FakeEnv(db, r2, ai, vectorize)

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "ready"
    assert db.documents["doc_1"]["error"] == ""
    # D1 chunks were still written, usable for keyword fallback.
    assert len(db.chunks) > 0


@pytest.mark.asyncio
async def test_process_document_toMarkdown_error_result_shape_marks_error():
    doc = _base_document()
    db = FakeD1Binding(doc)
    r2 = FakeR2Bucket()
    r2.objects[doc["r2_key"]] = FakeR2Object(b"garbage")
    ai = FakeAI(markdown_result={"format": "error", "error": "corrupt pdf"})
    env = FakeEnv(db, r2, ai)

    await process_document(env, doc["id"])

    assert db.documents["doc_1"]["status"] == "error"
    assert "corrupt pdf" in db.documents["doc_1"]["error"]
