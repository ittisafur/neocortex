"""Repo for the `prompt_templates` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`getPromptTemplate`'s SELECT +
upsert). Template body validation / seed-from-code stays in the HTTP layer
— this repo only owns get + upsert by template id (`default` / `bn-IN`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class PromptTemplatesRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def get(self, template_id: str) -> dict[str, Any] | None:
        return await self._db.first(
            "SELECT * FROM prompt_templates WHERE id = ?", template_id
        )

    async def upsert(self, template_id: str, body: str) -> dict[str, Any]:
        """Insert or replace body + updated_at for `template_id`."""
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO prompt_templates (id, body, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                body = excluded.body,
                updated_at = excluded.updated_at
            """,
            template_id,
            body,
            now,
        )
        row = await self.get(template_id)
        assert row is not None
        return row
