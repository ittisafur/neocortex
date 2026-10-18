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

from neocortex.db.d1 import D1


class ChunksRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def replace_for_document(
        self, document_id: str, profile_id: str, texts: list[str]
    ) -> list[str]:
        """Delete existing chunks for `document_id`, insert `texts` in order
        (chunk_index = position in the list), and return the new chunk ids
        in the same order. Mirrors `replaceChunks` in documents.ts.
        """
        await self._db.run(
            "DELETE FROM knowledge_chunks WHERE document_id = ?", document_id
        )
        now = datetime.now(timezone.utc).isoformat()
        ids: list[str] = []
        for chunk_index, text in enumerate(texts):
            chunk_id = "chk_" + uuid.uuid4().hex
            ids.append(chunk_id)
            await self._db.run(
                """
                INSERT INTO knowledge_chunks (id, document_id, profile_id, chunk_index, text, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                chunk_id,
                document_id,
                profile_id,
                chunk_index,
                text,
                now,
            )
        return ids

    async def list_for_profile(self, profile_id: str) -> list[dict[str, Any]]:
        """All chunks for `profile_id` whose parent document is active and
        ready (mirrors the JOIN in `listChunksForProfile`). Each dict has at
        least `id`, `text`, `document_id`."""
        return await self._db.all(
            """
            SELECT c.id, c.text, c.document_id
            FROM knowledge_chunks c
            JOIN knowledge_documents d ON d.id = c.document_id
            WHERE c.profile_id = ? AND d.active = 1 AND d.status = 'ready'
            """,
            profile_id,
        )
