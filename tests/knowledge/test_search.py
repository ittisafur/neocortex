"""Tests for `neocortex.knowledge.search` — `keyword_score` (pure function)
and `search_knowledge` against a fake env (vector happy path, vector-raises
-> keyword fallback, no-hits -> sentinel).
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.knowledge.search import NO_COMPANY_INFO, keyword_score, search_knowledge

# --- keyword_score -----------------------------------------------------------


def test_keyword_score_all_terms_found():
    assert keyword_score("plumbing emergency", "we handle plumbing emergency calls 24/7") == 1.0


def test_keyword_score_partial_match():
    # "plumbing" found, "unicorn" not found -> 1/2.
    assert keyword_score("plumbing unicorn", "we handle plumbing calls") == 0.5


def test_keyword_score_no_match_returns_zero():
    assert keyword_score("unicorn dragon", "we handle plumbing calls") == 0.0


def test_keyword_score_ignores_short_terms():
    # "to" and "we" are length <= 2, filtered out; "plumbing" is the only
    # qualifying term and it's found, so score is 1.0, not diluted by the
    # filtered-out short terms.
    assert keyword_score("to we plumbing", "we handle plumbing calls") == 1.0


def test_keyword_score_empty_query_returns_zero():
    assert keyword_score("", "any text at all") == 0.0


def test_keyword_score_query_with_only_short_terms_returns_zero():
    assert keyword_score("to a an", "any text at all") == 0.0


def test_keyword_score_is_case_insensitive():
    assert keyword_score("PLUMBING", "we fix plumbing issues") == 1.0


# --- search_knowledge --------------------------------------------------------


class _FakeD1Result:
    def __init__(self, results: list | None = None) -> None:
        self.success = True
        self.results = results if results is not None else []
        self.meta: dict = {}


class _FakeStmt:
    def __init__(self, binding: "_FakeDB", sql: str) -> None:
        self._binding = binding
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_FakeStmt":
        self._params = params
        return self

    async def run(self) -> _FakeD1Result:
        return self._binding._run(self._sql, self._params)

    async def first(self):
        return None


class _FakeDB:
    """Minimal `env.DB` fake backing `ChunksRepo.list_for_profile` only —
    the single query `search_knowledge`'s keyword-fallback path issues."""

    def __init__(self, chunks: list[dict] | None = None) -> None:
        self._chunks = chunks or []

    def prepare(self, sql: str) -> _FakeStmt:
        return _FakeStmt(self, sql)

    def _run(self, sql: str, params: tuple[Any, ...]) -> _FakeD1Result:
        normalized = " ".join(sql.split()).upper()
        if normalized.startswith("SELECT C.ID, C.TEXT, C.DOCUMENT_ID"):
            (profile_id,) = params
            rows = [dict(c) for c in self._chunks if c["profile_id"] == profile_id]
            return _FakeD1Result(results=rows)
        raise NotImplementedError(f"_FakeDB._run doesn't know how to handle: {sql!r}")


class _FakeAI:
    """Fake `env.AI` — only handles the embedding-model call `embed_texts`
    issues (`{"text": [...]}` -> `{"data": [[...], ...]}`)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def run(self, model: str, payload: dict) -> dict:
        self.calls.append((model, payload))
        texts = payload.get("text", [])
        return {"data": [[0.1, 0.2, 0.3] for _ in texts]}


class _FakeVectorize:
    def __init__(self, result: dict | None = None, raises: Exception | None = None) -> None:
        self._result = result
        self._raises = raises
        self.calls: list[tuple[Any, dict]] = []

    async def query(self, vector: Any, options: dict) -> dict:
        self.calls.append((vector, options))
        if self._raises is not None:
            raise self._raises
        return self._result or {"matches": []}


class _FakeEnv:
    def __init__(self, db: _FakeDB, ai: _FakeAI, vectorize: _FakeVectorize | None = None) -> None:
        self.DB = db
        self.AI = ai
        if vectorize is not None:
            self.VECTORIZE = vectorize


@pytest.mark.asyncio
async def test_search_knowledge_returns_sentinel_for_empty_question():
    env = _FakeEnv(_FakeDB(), _FakeAI())

    result = await search_knowledge(env, "prof_1", "   ", top_k=5)

    assert result == {"snippets": NO_COMPANY_INFO, "hits": []}


@pytest.mark.asyncio
async def test_search_knowledge_vector_happy_path():
    vectorize = _FakeVectorize(
        result={
            "matches": [
                {
                    "score": 0.9,
                    "id": "chk_1",
                    "metadata": {"text": "We offer 24/7 plumbing service.", "document_id": "doc_1"},
                },
                {
                    "score": 0.5,
                    "id": "chk_2",
                    "metadata": {"text": "Emergency call-outs available.", "document_id": "doc_1"},
                },
                # Empty text must be filtered out.
                {"score": 0.1, "id": "chk_3", "metadata": {"text": "", "document_id": "doc_1"}},
            ]
        }
    )
    env = _FakeEnv(_FakeDB(), _FakeAI(), vectorize)

    result = await search_knowledge(env, "prof_1", "plumbing emergency", top_k=5)

    assert len(result["hits"]) == 2
    assert result["hits"][0] == {
        "text": "We offer 24/7 plumbing service.",
        "score": 0.9,
        "chunk_id": "chk_1",
        "document_id": "doc_1",
    }
    assert "We offer 24/7 plumbing service." in result["snippets"]
    assert "Emergency call-outs available." in result["snippets"]
    # Vectorize was called with the expected filter/topK shape.
    _, options = vectorize.calls[0]
    assert options["topK"] == 5
    assert options["filter"] == {"profile_id": "prof_1"}


@pytest.mark.asyncio
async def test_search_knowledge_vector_raises_falls_back_to_keyword():
    vectorize = _FakeVectorize(raises=RuntimeError("vectorize unavailable"))
    chunks = [
        {"id": "chk_1", "text": "We offer plumbing repair services.", "document_id": "doc_1", "profile_id": "prof_1"},
        {"id": "chk_2", "text": "Completely unrelated gardening content.", "document_id": "doc_1", "profile_id": "prof_1"},
    ]
    env = _FakeEnv(_FakeDB(chunks), _FakeAI(), vectorize)

    result = await search_knowledge(env, "prof_1", "plumbing repair", top_k=5)

    assert len(result["hits"]) == 1
    assert result["hits"][0]["chunk_id"] == "chk_1"
    assert result["hits"][0]["score"] > 0
    assert "plumbing repair" in result["snippets"]


@pytest.mark.asyncio
async def test_search_knowledge_no_vectorize_binding_falls_back_to_keyword():
    chunks = [
        {"id": "chk_1", "text": "We offer plumbing repair services.", "document_id": "doc_1", "profile_id": "prof_1"},
    ]
    env = _FakeEnv(_FakeDB(chunks), _FakeAI())  # no VECTORIZE attribute at all

    result = await search_knowledge(env, "prof_1", "plumbing", top_k=5)

    assert len(result["hits"]) == 1
    assert result["hits"][0]["chunk_id"] == "chk_1"


@pytest.mark.asyncio
async def test_search_knowledge_no_hits_anywhere_returns_sentinel():
    vectorize = _FakeVectorize(result={"matches": []})
    chunks = [
        {"id": "chk_1", "text": "Completely unrelated gardening content.", "document_id": "doc_1", "profile_id": "prof_1"},
    ]
    env = _FakeEnv(_FakeDB(chunks), _FakeAI(), vectorize)

    result = await search_knowledge(env, "prof_1", "plumbing emergency", top_k=5)

    assert result == {"snippets": NO_COMPANY_INFO, "hits": []}


@pytest.mark.asyncio
async def test_search_knowledge_truncates_and_collapses_whitespace_in_snippets():
    long_text = "word " * 300  # far more than 600 chars once joined
    vectorize = _FakeVectorize(
        result={
            "matches": [
                {"score": 1.0, "id": "chk_1", "metadata": {"text": long_text, "document_id": "doc_1"}},
            ]
        }
    )
    env = _FakeEnv(_FakeDB(), _FakeAI(), vectorize)

    result = await search_knowledge(env, "prof_1", "word", top_k=5)

    assert len(result["snippets"]) <= 600
    assert "  " not in result["snippets"]
