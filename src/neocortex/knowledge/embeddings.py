"""Shared embedding helper for the knowledge vertical.

Both the PDF ingestion pipeline (embeds chunk text before a Vectorize
upsert) and semantic search (embeds the query text before a Vectorize
query) need the exact same model/shape — defined once here so neither
diverges.

Mirrors `embed()` in the original `atlas-legacy/src/services/knowledge.ts`:
`env.AI.run("@cf/baai/bge-m3", { text: [...] })` -> `{ data: number[][] }`,
one 1024-dim vector per input string, same order as the input list. 1024-dim
cosine already matches the existing `neocortex-index` Vectorize index
(see `wrangler.jsonc` / `.notes/knowledge-base/architecture.md`), so no
re-dimensioning is needed.
"""

from __future__ import annotations

from typing import Any

EMBEDDING_MODEL = "@cf/baai/bge-m3"


async def embed_texts(env: Any, texts: list[str]) -> list[list[float]]:
    """Embed a batch of strings. Returns one vector per input, same order.

    Returns `[]` for an empty `texts` list without calling the AI binding
    (consistent with this codebase's "no surprise network calls" style —
    see callers to decide what an empty result should mean for them, e.g.
    skip a Vectorize upsert/query entirely rather than call it with `[]`).
    """
    if not texts:
        return []
    result = await env.AI.run(EMBEDDING_MODEL, {"text": texts})
    data = getattr(result, "data", None)
    if data is None and isinstance(result, dict):
        data = result.get("data")
    to_py = getattr(data, "to_py", None)
    if callable(to_py):
        data = to_py()
    return list(data) if data else []
