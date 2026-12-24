"""Repo for the `knowledge_chunks` table. See
`infra/migrations/0002_atlas.sql` for schema.

CRUD only — no chunking/embedding logic lives here. This gives the
embedding/Vectorize pipeline (built separately, later) a clean, obvious API:
`replace_for_document` to (re)populate a document's chunks after it parses
PDF text into pieces, and `list_for_profile` to pull all searchable text for
a profile. Ported from `replaceChunks`/`listChunksForProfile` in
`atlas-legacy/src/db/documents.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, insert, select

from neocortex.db.models import KnowledgeChunk, KnowledgeDocument
from neocortex.db.session import Database

# Six bound columns per row; stay under D1's 100-parameter cap.
_CHUNK_INSERT_BATCH = 16


class ChunksRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def replace_for_document(
        self, document_id: str, profile_id: str, texts: list[str]
    ) -> list[str]:
        """Delete existing chunks for `document_id`, insert `texts` in order
        (chunk_index = position in the list), and return the new chunk ids
        in the same order. Mirrors `replaceChunks` in documents.ts.
        """
        now = datetime.now(timezone.utc).isoformat()
        ids: list[str] = []
        rows: list[dict[str, Any]] = []
        for chunk_index, text in enumerate(texts):
            chunk_id = "chk_" + uuid.uuid4().hex
            ids.append(chunk_id)
            rows.append(
                {
                    "id": chunk_id,
                    "document_id": document_id,
                    "profile_id": profile_id,
                    "chunk_index": chunk_index,
                    "text": text,
                    "created_at": now,
                }
            )
        with self._db.session() as session:
            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
            )
            for start in range(0, len(rows), _CHUNK_INSERT_BATCH):
                batch = rows[start : start + _CHUNK_INSERT_BATCH]
                session.execute(insert(KnowledgeChunk).values(batch))
        return ids

    async def list_for_profile(self, profile_id: str) -> list[dict[str, Any]]:
        """All chunks for `profile_id` whose parent document is active and
        ready (mirrors the JOIN in `listChunksForProfile`). Each dict has at
        least `id`, `text`, `document_id`."""
        with self._db.session() as session:
            result = session.execute(
                select(
                    KnowledgeChunk.id,
                    KnowledgeChunk.text,
                    KnowledgeChunk.document_id,
                )
                .join(
                    KnowledgeDocument,
                    KnowledgeDocument.id == KnowledgeChunk.document_id,
                )
                .where(
                    KnowledgeChunk.profile_id == profile_id,
                    KnowledgeDocument.active == 1,
                    KnowledgeDocument.status == "ready",
                )
            )
            return [
                {"id": row.id, "text": row.text, "document_id": row.document_id}
                for row in result
            ]
