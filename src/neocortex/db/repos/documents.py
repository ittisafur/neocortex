"""Repo for the `knowledge_documents` table. See
`infra/migrations/0002_atlas.sql` for schema.

CRUD only — no R2 I/O, no PDF parsing/chunking/embedding. Ported from the
plain-CRUD surface of `atlas-legacy/src/db/documents.ts` (`listDocuments`,
`getDocument`, `createDocument`, `updateDocument`, `deleteDocument`,
`listActiveReadyDocuments`); the ingestion pipeline (R2 upload, chunking,
Vectorize) is built separately against this repo's method signatures.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class DocumentsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list(self, profile_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            "SELECT * FROM knowledge_documents WHERE profile_id = ? ORDER BY uploaded_at DESC",
            profile_id,
        )

    async def get(self, document_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM knowledge_documents WHERE id = ?", document_id
        )

    async def create(
        self,
        *,
        profile_id: str,
        filename: str,
        r2_key: str,
        content_type: str = "application/pdf",
        byte_size: int = 0,
    ) -> dict[str, Any]:
        """Insert a new document row: status='pending', version=1, active=1,
        error="", processed_at="". Returns the created row via `get()`.

        Id is prefixed `doc_` (not specified in the phase-1 spec, which only
        pins down the `prof_`/`icp_` prefixes explicitly) to match this
        table's id shape in the original `atlas-legacy` TypeScript Worker
        (`newId("doc")` in `documents.ts`) and keep ids visually
        self-describing across the whole `company knowledge` vertical.
        """
        document_id = "doc_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO knowledge_documents (
                id, profile_id, filename, r2_key, content_type, byte_size,
                status, version, active, error, uploaded_at, processed_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', 1, 1, '', ?, '')
            """,
            document_id,
            profile_id,
            filename,
            r2_key,
            content_type,
            byte_size,
            now,
        )
        created = await self.get(document_id)
        assert created is not None  # just inserted; must exist
        return created

    async def update_status(
        self,
        document_id: str,
        *,
        status: str,
        error: str = "",
        processed_at: str = "",
    ) -> None:
        await self._db.run(
            "UPDATE knowledge_documents SET status = ?, error = ?, processed_at = ? WHERE id = ?",
            status,
            error,
            processed_at,
            document_id,
        )

    async def set_active(self, document_id: str, active: bool) -> None:
        await self._db.run(
            "UPDATE knowledge_documents SET active = ? WHERE id = ?",
            1 if active else 0,
            document_id,
        )

    async def delete(self, document_id: str) -> None:
        """Delete a document's chunks, then the document row itself."""
        await self._db.run(
            "DELETE FROM knowledge_chunks WHERE document_id = ?", document_id
        )
        await self._db.run(
            "DELETE FROM knowledge_documents WHERE id = ?", document_id
        )

    async def list_active_ready(self, profile_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            """
            SELECT * FROM knowledge_documents
            WHERE profile_id = ? AND active = 1 AND status = 'ready'
            ORDER BY uploaded_at DESC
            """,
            profile_id,
        )
