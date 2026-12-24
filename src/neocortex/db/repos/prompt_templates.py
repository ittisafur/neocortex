"""Repo for the `prompt_templates` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`getPromptTemplate`'s SELECT +
upsert). Template body validation / seed-from-code stays in the HTTP layer
— this repo only owns get + upsert by template id (`default` / `bn-IN`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from neocortex.db.models import PromptTemplate
from neocortex.db.session import Database, row_to_dict


class PromptTemplatesRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get(self, template_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(PromptTemplate).where(PromptTemplate.id == template_id)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def upsert(self, template_id: str, body: str) -> dict[str, Any]:
        """Insert or replace body + updated_at for `template_id`."""
        now = datetime.now(timezone.utc).isoformat()
        stmt = insert(PromptTemplate).values(id=template_id, body=body, updated_at=now)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={"body": stmt.excluded.body, "updated_at": stmt.excluded.updated_at},
        )
        with self._db.session() as session:
            session.execute(stmt)
        row = await self.get(template_id)
        assert row is not None
        return row
