"""Repo for the `runtime_settings` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`getSettings` row load /
`updateSettings` upsert / `getRuntimeValue` / `setRuntimeValue`). Env-default
merging (`defaultSettings`) stays in the HTTP/settings layer — this repo
only owns key/value persistence for `GET/POST /internal/settings` and
related admin paths.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from neocortex.db.models import RuntimeSetting
from neocortex.db.session import Database, row_to_dict


class RuntimeSettingsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list(self) -> list[dict[str, Any]]:
        """All key/value rows (unordered — callers merge into defaults)."""
        with self._db.session() as session:
            rows = session.scalars(select(RuntimeSetting)).all()
            return [row_to_dict(row) for row in rows]

    async def get(self, key: str) -> str:
        """Return the stored value, or `""` if the key is absent (never
        returns None — D1 bind / never-NULL convention).
        """
        with self._db.session() as session:
            row = session.scalars(
                select(RuntimeSetting).where(RuntimeSetting.key == key)
            ).first()
            return str(row.value) if row is not None else ""

    async def set(self, key: str, value: str) -> None:
        """Upsert one key (`ON CONFLICT DO UPDATE`), mirrors
        `setRuntimeValue` / the per-key loop in `updateSettings`.
        """
        stmt = insert(RuntimeSetting).values(key=key, value=value)
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={"value": stmt.excluded.value},
        )
        with self._db.session() as session:
            session.execute(stmt)

    async def set_many(self, values: dict[str, str]) -> None:
        """Upsert every entry in `values` (used by settings PATCH)."""
        for key, value in values.items():
            await self.set(key, value)
