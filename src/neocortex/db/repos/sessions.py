"""Repo for the `sessions` table. See `infra/migrations/0001_init.sql` for schema."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class SessionsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def create(
        self,
        *,
        id: str | None = None,
        user_id: str,
        token: str,
        expires_at: str,
        ip_address: str = "",
        user_agent: str = "",
    ) -> None:
        """Insert a new session row. Generates a uuid4 hex id if `id` is not given.

        `ip_address`/`user_agent` default to "" rather than None: binding a
        Python None into D1 currently raises D1Error (see neocortex.db.d1 —
        a confirmed workers-py + D1 FFI bug, not a bug in this method).
        """
        session_id = id or uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO sessions (id, user_id, token, expires_at, ip_address, user_agent, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            session_id,
            user_id,
            token,
            expires_at,
            ip_address,
            user_agent,
            now,
        )

    async def get_by_token(self, token: str) -> dict[str, Any] | None:
        return await self._db.first("SELECT * FROM sessions WHERE token = ?", token)

    async def delete_by_token(self, token: str) -> None:
        await self._db.run("DELETE FROM sessions WHERE token = ?", token)

    async def delete_by_user_id(self, user_id: str) -> None:
        """Revoke every session of a user (role/password change, etc.)."""
        await self._db.run("DELETE FROM sessions WHERE user_id = ?", user_id)
