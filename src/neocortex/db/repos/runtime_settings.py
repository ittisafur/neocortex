"""Repo for the `runtime_settings` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`getSettings` row load /
`updateSettings` upsert / `getRuntimeValue` / `setRuntimeValue`). Env-default
merging (`defaultSettings`) stays in the HTTP/settings layer — this repo
only owns key/value persistence for `GET/POST /internal/settings` and
related admin paths.
"""

from __future__ import annotations

from typing import Any

from neocortex.db.d1 import D1


class RuntimeSettingsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list(self) -> list[dict[str, Any]]:
        """All key/value rows (unordered — callers merge into defaults)."""
        return await self._db.all("SELECT * FROM runtime_settings")

    async def get(self, key: str) -> str:
        """Return the stored value, or `""` if the key is absent (never
        returns None — D1 bind / never-NULL convention).
        """
        row = await self._db.first(
            "SELECT value FROM runtime_settings WHERE key = ?", key
        )
        return str(row["value"]) if row else ""

    async def set(self, key: str, value: str) -> None:
        """Upsert one key (`ON CONFLICT DO UPDATE`), mirrors
        `setRuntimeValue` / the per-key loop in `updateSettings`.
        """
        await self._db.run(
            """
            INSERT INTO runtime_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            key,
            value,
        )

    async def set_many(self, values: dict[str, str]) -> None:
        """Upsert every entry in `values` (used by settings PATCH)."""
        for key, value in values.items():
            await self.set(key, value)
