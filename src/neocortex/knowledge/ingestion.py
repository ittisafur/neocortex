"""PDF/document ingestion pipeline for the `company knowledge` vertical.

Everything here is pure-Python / testable-without-a-Workflow-runtime, per
the brief: `chunk_text` and `document_object_key` are pure functions (no
Cloudflare binding at all); `extract_text` and `process_document` need
`env` but are plain `async def`s, not Workflow steps — the `KnowledgeIndexWorkflow`
class (reported separately for insertion into `src/entry.py`, NOT edited
here — see that file's docstring on why concurrent edits to it are
currently centralized) is kept to a one-line `step.do(...)` wrapper around
`process_document` so almost nothing here requires a real Workflow runtime
to unit test.

Ported from `atlas-legacy/src/services/knowledge.ts`
(`chunkText`/`processKnowledgeIndex`) and
`atlas-legacy/src/db/documents.ts` (`knowledgeObjectKey`) — logic only,
not code; adapted to this repo's conventions (`DocumentsRepo`/`ChunksRepo`,
the schema's "never bind None" rule, `embed_texts`).

UNVERIFIED BINDING CALL SHAPES (flagged again at each call site below, and
summarized in the final report) — same category as the D1/Workflow
bindings that were both confirmed correct only after a real
`pywrangler deploy` check:
  1. `AI.toMarkdown()`'s exact blob-construction shape (`extract_text`).
  2. Reading an R2 `GetResult`'s body as bytes (`_read_r2_object_bytes`).
  3. `VECTORIZE.upsert()`'s payload shape (`process_document`, step 7).
None of these have local precedent elsewhere in this repo to confirm
against (checked: no R2/Vectorize/AI.toMarkdown usage anywhere else under
`src/`).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import DBAPIError
from workers import Blob

from neocortex.db.repos.chunks import ChunksRepo
from neocortex.db.repos.documents import DocumentsRepo
from neocortex.db.session import Database
from neocortex.knowledge.embeddings import embed_texts
from neocortex.knowledge.errors import error_text
from neocortex.knowledge.schemas import ToMarkdownResult

def _to_py(value: Any) -> Any:
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        return to_py()
    return value


_WHITESPACE_RE = re.compile(r"\s+")
_UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_LEADING_DOTS_RE = re.compile(r"^\.+")


def chunk_text(raw: str, size: int = 800, overlap: int = 120) -> list[str]:
    """Port of `chunkText` in `atlas-legacy/src/services/knowledge.ts`:
    collapse all whitespace runs to a single space, trim, then slide a
    window of `size` chars forward by `size - overlap` each step, keeping
    only chunks whose *stripped* length is > 40 chars.

    Pure function — no Cloudflare binding, trivially unit-testable.
    """
    text = _WHITESPACE_RE.sub(" ", raw or "").strip()
    if not text:
        return []

    chunks: list[str] = []
    i = 0
    while i < len(text):
        chunks.append(text[i : i + size])
        i += size - overlap

    return [c for c in chunks if len(c.strip()) > 40]


def document_object_key(profile_id: str, document_id: str, filename: str) -> str:
    """Port of `knowledgeObjectKey` in `atlas-legacy/src/db/documents.ts`:
    sanitize `filename` down to `[A-Za-z0-9._-]`, strip leading dots,
    default to `"document.txt"` if that leaves nothing, then build
    `knowledge/{profile_id}/{document_id}/{safe_filename}`.
    """
    safe = _UNSAFE_FILENAME_RE.sub("_", filename or "")
    safe = _LEADING_DOTS_RE.sub("", safe) or "document.txt"
    return f"knowledge/{profile_id}/{document_id}/{safe}"


async def extract_text(env: Any, r2_object_bytes: bytes, filename: str, content_type: str) -> str:
    """Convert a document's raw bytes to plain text via Workers AI's
    `toMarkdown`.

    UNVERIFIED BINDING CALL SHAPE: the documented JS API is

        const converted = await env.AI.toMarkdown(
          { name: filename, blob: new Blob([bytes], { type: contentType }) },
          { conversionOptions: { output: { format: "text" } } },
        );

    We build the `blob` value with `workers.Blob` (`workers/blob.py`,
    installed in this repo's `.venv`) since its constructor
    (`Blob(blob_parts, content_type=...)`) accepts raw Python `bytes` for
    `blob_parts` and produces a real JS `Blob` under the hood via
    `js.Blob.new(...)`. Everything else (the two positional dict args to
    `toMarkdown`, and whether `conversionOptions` is the correct kwarg
    name) is passed through as plain Python dicts and relies on
    `workers.rpc.python_to_rpc` to convert them the same way
    `embeddings.py`'s `env.AI.run(model, {"text": texts})` call already
    does successfully for a different `AI` method — but `toMarkdown`
    itself has no usage precedent anywhere in this repo. Flagged for
    live-deploy verification.

    Raises a `RuntimeError` with a useful message (never returns silently
    empty text) if the call itself blows up, or if the result comes back
    in the documented "error" shape.
    """
    blob = Blob(r2_object_bytes, content_type=content_type or "application/octet-stream")

    try:
        converted = await env.AI.toMarkdown(
            {"name": filename, "blob": blob},
            {"conversionOptions": {"output": {"format": "text"}}},
        )
    except Exception as exc:  # noqa: BLE001 - re-raised with context below
        raise RuntimeError(f"AI.toMarkdown call failed for {filename!r}: {exc}") from exc

    converted = _to_py(converted)
    result = converted[0] if isinstance(converted, list) else converted

    if not result:
        raise RuntimeError(f"AI.toMarkdown returned an empty result for {filename!r}")

    if not isinstance(result, dict):
        result = {
            "format": getattr(result, "format", None),
            "error": getattr(result, "error", None),
            "data": getattr(result, "data", None),
        }
    parsed = ToMarkdownResult.model_validate(result)
    fmt = parsed.format
    error = parsed.error
    data = parsed.data

    if fmt == "error":
        raise RuntimeError(f"AI.toMarkdown conversion failed for {filename!r}: {error or 'unknown error'}")

    return data or ""


async def _read_r2_object_bytes(obj: Any) -> bytes:
    """Best-effort extraction of the raw bytes from an R2 `GetResult`-like
    object (as returned by `await env.KNOWLEDGE.get(key)`).

    UNVERIFIED BINDING CALL SHAPE: no R2 usage precedent exists anywhere
    else in this repo (checked). The documented R2 `GetResult`/
    `R2ObjectBody` JS API exposes `.blob(): Promise<Blob>`,
    `.arrayBuffer(): Promise<ArrayBuffer>`, and `.text(): Promise<string>`.
    We call `.blob()` first because `workers-py`'s RPC layer
    (`workers/rpc.py::_python_from_rpc_default_converter`) special-cases a
    returned JS `Blob` by automatically wrapping it in `workers.Blob` —
    the one R2 read path with an existing, already-tested Python wrapper
    (`Blob.bytes()` in `workers/blob.py`, which itself does
    `(await self.js_object.arrayBuffer()).to_bytes()`), instead of us
    hand-rolling an ArrayBuffer->bytes conversion against an unconfirmed
    binding shape. Falls back to `.arrayBuffer()` + `.to_py()`/`bytes()`
    if `.blob()` doesn't come back as something with a `.bytes()` method
    (e.g. a different workers-py version, or R2 not actually returning a
    real JS Blob from `.blob()`).
    """
    blob = await obj.blob()
    to_bytes = getattr(blob, "bytes", None)
    if callable(to_bytes):
        return await to_bytes()

    array_buffer = await obj.arrayBuffer()
    to_py = getattr(array_buffer, "to_py", None)
    if callable(to_py):
        return bytes(to_py())
    return bytes(array_buffer)


async def process_document(env: Any, document_id: str) -> None:
    """Orchestrates the full ingestion pipeline for one document, mirroring
    `processKnowledgeIndex` in `atlas-legacy/src/services/knowledge.ts`.

    Intentionally a plain `async def`, not a Workflow step itself — the
    `KnowledgeIndexWorkflow.run()` method (reported separately for `entry.py`)
    wraps a single call to this function in one `step.do(...)`, so all the
    real branching/error-handling logic lives here where it's unit-testable
    against a fake `env` with no Workflow runtime at all.
    """
    try:
        await _process_document(env, document_id)
    except DBAPIError as exc:
        # `entry.py` stores `str(exc)` on the job; keep SQL out of that text.
        raise RuntimeError(error_text(exc)) from exc


async def _process_document(env: Any, document_id: str) -> None:
    db = Database(env.DB)
    documents = DocumentsRepo(db)

    doc = await documents.get(document_id)
    if doc is None:
        return

    await documents.update_status(document_id, status="processing")

    obj = await env.KNOWLEDGE.get(doc["r2_key"])
    if obj is None:
        await documents.update_status(
            document_id, status="error", error="Document missing from R2"
        )
        return

    raw_bytes = await _read_r2_object_bytes(obj)

    try:
        text = await extract_text(env, raw_bytes, doc["filename"], doc["content_type"])
    except Exception as exc:  # noqa: BLE001 - message surfaced to the document row
        await documents.update_status(document_id, status="error", error=error_text(exc))
        return

    chunks = chunk_text(text)
    if not chunks:
        await documents.update_status(
            document_id, status="error", error="No extractable text"
        )
        return

    chunk_ids = await ChunksRepo(db).replace_for_document(
        document_id, doc["profile_id"], chunks
    )

    # Vectorize upsert failure must NOT mark the document as errored — the
    # D1 chunks are still usable for keyword-fallback search (mirrors the
    # TS comment "D1 chunks still usable for keyword fallback").
    #
    # UNVERIFIED BINDING CALL SHAPE: `env.VECTORIZE.upsert()`'s documented
    # JS API takes a list of `{id, values, metadata}` dicts; no usage
    # precedent elsewhere in this repo to confirm the exact kwarg/call
    # shape against. Flagged for live-deploy verification.
    try:
        vectors = await embed_texts(env, chunks)
        upserts = [
            {
                "id": chunk_ids[i],
                "values": vectors[i],
                "metadata": {
                    "profile_id": doc["profile_id"],
                    "document_id": document_id,
                    "text": chunks[i][:500],
                },
            }
            for i in range(len(chunk_ids))
            if i < len(vectors) and vectors[i]
        ]
        if upserts and hasattr(env, "VECTORIZE"):
            await env.VECTORIZE.upsert(upserts)
    except Exception:  # noqa: BLE001 - swallowed by design, see comment above
        pass

    now = datetime.now(timezone.utc).isoformat()
    await documents.update_status(document_id, status="ready", processed_at=now)
