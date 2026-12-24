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

from sqlalchemy import delete, select, update

from neocortex.db.models import KnowledgeChunk, KnowledgeDocument
from neocortex.db.repos.profiles import bind_database
from neocortex.db.session import row_to_dict


class DocumentsRepo:
    def __init__(self, db: Any) -> None:
        self._db = bind_database(db)

    async def list(self, profile_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.profile_id == profile_id)
                .order_by(KnowledgeDocument.uploaded_at.desc())
            ).all()
            return [row_to_dict(row) for row in rows]

    async def get(self, document_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
            ).first()
            return row_to_dict(row) if row is not None else None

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
        with self._db.session() as session:
            session.add(
                KnowledgeDocument(
                    id=document_id,
                    profile_id=profile_id,
                    filename=filename,
                    r2_key=r2_key,
                    content_type=content_type,
                    byte_size=byte_size,
                    status="pending",
                    version=1,
                    active=1,
                    error="",
                    uploaded_at=now,
                    processed_at="",
                )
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
        with self._db.session() as session:
            session.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == document_id)
                .values(status=status, error=error, processed_at=processed_at)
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

        values: dict[str, Any] = {}
        if filename is not None:
            values["filename"] = filename
        if profile_id is not None:
            values["profile_id"] = profile_id
        if content_type is not None:
            values["content_type"] = content_type
        if byte_size is not None:
            values["byte_size"] = byte_size
            values["status"] = "pending"
            values["error"] = ""
            values["version"] = KnowledgeDocument.version + 1
        if r2_key is not None:
            values["r2_key"] = r2_key

        if not values:
            return existing

        with self._db.session() as session:
            session.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == document_id)
                .values(**values)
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
        with self._db.session() as session:
            session.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == document_id)
                .values(r2_key=r2_key)
            )

    async def set_active(self, document_id: str, active: bool) -> None:
        with self._db.session() as session:
            session.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == document_id)
                .values(active=1 if active else 0)
            )

    async def delete(self, document_id: str) -> None:
        """Delete a document's chunks, then the document row itself."""
        with self._db.session() as session:
            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
            )
            session.execute(
                delete(KnowledgeDocument).where(KnowledgeDocument.id == document_id)
            )

    async def list_active_ready(self, profile_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.profile_id == profile_id,
                    KnowledgeDocument.active == 1,
                    KnowledgeDocument.status == "ready",
                )
                .order_by(KnowledgeDocument.uploaded_at.desc())
            ).all()
            return [row_to_dict(row) for row in rows]
