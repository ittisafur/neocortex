"""Repo for the `icps` table. See `infra/migrations/0002_atlas.sql` for
schema.

CRUD only — no LLM generation logic here. Ported from
`atlas-legacy/src/db/icps.ts` (`mapIcp`/`listIcps`/`getIcp`/`createIcp`/
`setIcpStatus`); the ICP-generation pipeline (built separately, later) calls
`create()` with whatever `icp` dict its LLM call produces.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1

VALID_STATUSES = ("draft", "approved", "archived")


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw `icps` row into the public dict shape: `icp_json` is
    parsed into an `icp` key holding a real Python dict; the raw `icp_json`
    key is dropped."""
    mapped = dict(row)
    raw = mapped.pop("icp_json", "{}")
    mapped["icp"] = json.loads(raw) if raw else {}
    return mapped


class IcpsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list(self, profile_id: str = "") -> list[dict[str, Any]]:
        """All icps, optionally filtered by `profile_id`. Newest version
        first within a profile when filtered; newest `updated_at` first
        otherwise (mirrors `listIcps` in icps.ts).
        """
        if profile_id:
            rows = await self._db.all(
                "SELECT * FROM icps WHERE profile_id = ? ORDER BY version DESC, updated_at DESC",
                profile_id,
            )
        else:
            rows = await self._db.all("SELECT * FROM icps ORDER BY updated_at DESC")
        return [_map_row(row) for row in rows]

    async def get(self, icp_id: str) -> dict[str, Any] | None:
        row = await self._db.first("SELECT * FROM icps WHERE id = ?", icp_id)
        return _map_row(row) if row else None

    async def _next_version(self, profile_id: str) -> int:
        row = await self._db.first(
            "SELECT MAX(version) AS max_v FROM icps WHERE profile_id = ?", profile_id
        )
        max_v = row.get("max_v") if row else None
        return int(max_v or 0) + 1

    async def create(
        self, *, profile_id: str, title: str, prompt: str, icp: dict
    ) -> dict[str, Any]:
        """Insert a new icp row: status='draft', approved_at="", version =
        (max existing version for `profile_id`) + 1. Returns the created
        row via `get()`."""
        icp_id = "icp_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        version = await self._next_version(profile_id)
        await self._db.run(
            """
            INSERT INTO icps (
                id, profile_id, version, status, title, prompt, icp_json,
                approved_at, created_at, updated_at
            ) VALUES (?, ?, ?, 'draft', ?, ?, ?, '', ?, ?)
            """,
            icp_id,
            profile_id,
            version,
            title,
            prompt,
            json.dumps(icp),
            now,
            now,
        )
        created = await self.get(icp_id)
        assert created is not None  # just inserted; must exist
        return created

    async def set_status(self, icp_id: str, status: str) -> dict[str, Any] | None:
        """Set an icp's status (one of `VALID_STATUSES`; this method doesn't
        validate — callers in the HTTP layer are expected to reject invalid
        values before calling this). If `status == "approved"`, also sets
        `approved_at` to now; otherwise `approved_at` is left unchanged.
        Returns the updated row via `get()`, or None if `icp_id` doesn't
        exist.
        """
        existing = await self.get(icp_id)
        if existing is None:
            return None
        now = datetime.now(timezone.utc).isoformat()
        approved_at = now if status == "approved" else existing["approved_at"]
        await self._db.run(
            "UPDATE icps SET status = ?, approved_at = ?, updated_at = ? WHERE id = ?",
            status,
            approved_at,
            now,
            icp_id,
        )
        return await self.get(icp_id)
