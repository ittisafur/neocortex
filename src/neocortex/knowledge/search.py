"""Semantic search over a profile's company knowledge, with keyword fallback.

Ported from `searchKnowledge`/`keywordScore` in
`atlas-legacy/src/services/knowledge.ts`. Vector search is tried first
(Vectorize `.query()` filtered to the profile, via a Workers AI embedding of
the question) and falls through to TF-style keyword scoring over
`ChunksRepo.list_for_profile` on ANY failure (missing/misconfigured
VECTORIZE binding, embedding error, empty index, ...) — mirrors the TS
try/except-and-continue behavior exactly: a vector-search hiccup must never
turn a search request into a 500, it should just degrade to keyword search.

Only this module (within `neocortex.knowledge`) needs `env.VECTORIZE` /
`env.AI` for search — see `embeddings.py` for the shared embed helper both
this module and the (separately-built) ingestion pipeline use.
"""

from __future__ import annotations

import re
from typing import Any

from neocortex.db.d1 import D1, _to_py
from neocortex.db.repos.chunks import ChunksRepo
from neocortex.knowledge.embeddings import embed_texts

NO_COMPANY_INFO = "No approved company information found."

_SNIPPET_MAX_CHARS = 600
_WORD_SPLIT_RE = re.compile(r"\W+")
_WHITESPACE_RE = re.compile(r"\s+")


def keyword_score(query: str, text: str) -> float:
    """Fraction of `query`'s terms (lowercased, split on non-word chars,
    length > 2) found as substrings in `text` (also lowercased). `0.0` if
    `query` has no qualifying terms. Pure function — port of `keywordScore`
    in knowledge.ts, same semantics (substring containment, not token
    equality).
    """
    terms = [t for t in _WORD_SPLIT_RE.split(query.lower()) if len(t) > 2]
    if not terms:
        return 0.0
    haystack = text.lower()
    hits = sum(1 for t in terms if t in haystack)
    return hits / len(terms)


def _snippet(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text.strip())[:_SNIPPET_MAX_CHARS]


async def _vector_search(env: Any, profile_id: str, query: str, top_k: int) -> list[dict]:
    """Try Vectorize. Returns `[]` (never raises) on any failure, letting
    the caller fall through to keyword search — mirrors the TS
    try/except-and-continue around `env.VECTORIZE.query(...)`.

    CALL SHAPE — VERIFIED LIVE (2026-10-18): `env.VECTORIZE.query(vector,
    {"topK": ..., "returnMetadata": "all", "filter": {"profile_id": ...}})`
    returns a dict-like with `.matches`, each match a dict with `.score` /
    `.id` / `.metadata`. Confirmed correct against a real deploy — a raw
    Python dict for both the options object and the nested `filter` value
    converts correctly over RPC (workers-py's `python_to_rpc` runs
    pyodide's `to_js(..., dict_converter=Object.fromEntries)`, which
    recurses into nested dicts).

    GOTCHA that looked like a binding bug but wasn't: Cloudflare Vectorize
    requires an explicit metadata index (`wrangler vectorize
    create-metadata-index <index> --property-name=profile_id
    --type=string`) before `filter` can match anything on that property —
    and per Cloudflare's docs, vectors upserted *before* that metadata
    index existed are excluded from it until re-upserted. Also allow
    several minutes after creating the metadata index for it to actually
    become effective for Worker-binding queries (longer than it took to
    show up via the `wrangler vectorize` CLI/REST path in testing).
    """
    try:
        vectors = await embed_texts(env, [query])
        if not vectors or not vectors[0]:
            return []
        query_vector = vectors[0]
        result = await env.VECTORIZE.query(
            query_vector,
            {
                "topK": top_k,
                "returnMetadata": "all",
                "filter": {"profile_id": profile_id},
            },
        )
    except Exception:
        return []

    result = _to_py(result)
    matches = result.get("matches") if isinstance(result, dict) else getattr(result, "matches", None)
    matches = _to_py(matches) or []

    hits: list[dict] = []
    for match in matches:
        match = _to_py(match)
        if isinstance(match, dict):
            score = match.get("score", 0) or 0
            chunk_id = match.get("id", "")
            metadata = _to_py(match.get("metadata")) or {}
        else:
            score = getattr(match, "score", 0) or 0
            chunk_id = getattr(match, "id", "")
            metadata = _to_py(getattr(match, "metadata", None)) or {}

        text = str(metadata.get("text", "")) if isinstance(metadata, dict) else str(
            getattr(metadata, "text", "")
        )
        if not text.strip():
            continue
        document_id = (
            str(metadata.get("document_id", "")) if isinstance(metadata, dict) else str(
                getattr(metadata, "document_id", "")
            )
        )
        hits.append(
            {"text": text, "score": score, "chunk_id": chunk_id, "document_id": document_id}
        )
    return hits


async def _keyword_search(env: Any, profile_id: str, query: str, top_k: int) -> list[dict]:
    chunks = await ChunksRepo(D1(env.DB)).list_for_profile(profile_id)
    scored = [
        {
            "text": chunk["text"],
            "score": keyword_score(query, chunk["text"]),
            "chunk_id": chunk["id"],
            "document_id": chunk["document_id"],
        }
        for chunk in chunks
    ]
    scored = [hit for hit in scored if hit["score"] > 0]
    scored.sort(key=lambda hit: hit["score"], reverse=True)
    return scored[:top_k]


async def search_knowledge(env: Any, profile_id: str, question: str, top_k: int = 5) -> dict:
    """Returns `{"snippets": str, "hits": list[dict]}`. See module docstring
    for the vector-first/keyword-fallback strategy.
    """
    query = question.strip()
    if not query:
        return {"snippets": NO_COMPANY_INFO, "hits": []}

    hits = await _vector_search(env, profile_id, query, top_k)

    if not hits:
        hits = await _keyword_search(env, profile_id, query, top_k)

    if not hits:
        return {"snippets": NO_COMPANY_INFO, "hits": []}

    snippets = "\n\n".join(_snippet(hit["text"]) for hit in hits)
    return {"snippets": snippets, "hits": hits}
