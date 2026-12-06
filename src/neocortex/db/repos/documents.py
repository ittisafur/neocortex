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
        table's id shape in the original Atlas TypeScript Worker (legacy Atlas app)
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

    async def update_meta(
        self,
        document_id: str,
        *,
        filename: str | None = None,
        profile_id: str | None = None,
        content_type: str | None = None,
        byte_size: int | None = None,
        r2_key: str | None = None,
    ) -> dict[str, Any] | None:
        """Patch mutable document columns. When ``byte_size`` is supplied
        (content replace), reset status to ``pending``, clear ``error``, and
        increment ``version``."""
        existing = await self.get(document_id)
        if existing is None:
            return None

        sets: list[str] = []
        params: list[Any] = []

        if filename is not None:
            sets.append("filename = ?")
            params.append(filename)
        if profile_id is not None:
            sets.append("profile_id = ?")
            params.append(profile_id)
        if content_type is not None:
            sets.append("content_type = ?")
            params.append(content_type)
        if byte_size is not None:
            sets.append("byte_size = ?")
            params.append(byte_size)
            sets.append("status = ?")
            params.append("pending")
            sets.append("error = ?")
            params.append("")
            sets.append("version = version + 1")
        if r2_key is not None:
            sets.append("r2_key = ?")
            params.append(r2_key)

        if not sets:
            return existing

        params.append(document_id)
        await self._db.run(
            f"UPDATE knowledge_documents SET {', '.join(sets)} WHERE id = ?",
            *params,
        )
        return await self.get(document_id)

    async def set_r2_key(self, document_id: str, r2_key: str) -> None:
        """Re-key a document's R2 object pointer after upload.

        Needed because the real R2 key (`document_object_key(profile_id,
        document_id, filename)`) depends on the id this repo's own
        `create()` generates, so the upload route creates the row first
        with a placeholder key, then calls this once the real id is known
        — mirrors the `UPDATE knowledge_documents SET r2_key = ?` follow-up
        in `atlas-legacy/src/routes/knowledge.ts`'s upload handler.
        """
        await self._db.run(
            "UPDATE knowledge_documents SET r2_key = ? WHERE id = ?",
            r2_key,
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
