"""Repo for the `users` table. See `infra/migrations/0001_init.sql` for schema."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class UsersRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def count(self) -> int:
        row = await self._db.first("SELECT COUNT(*) AS n FROM users")
        return int(row["n"]) if row else 0

    async def get_by_email(self, email: str) -> dict[str, Any] | None:
        return await self._db.first("SELECT * FROM users WHERE email = ?", email)

    async def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        return await self._db.first("SELECT * FROM users WHERE id = ?", user_id)

    async def create(
        self,
        *,
        id: str | None = None,
        email: str,
        name: str = "",
        password_hash: str,
        role: str = "operator",
    ) -> None:
        """Insert a new user row. Generates a uuid4 hex id if `id` is not given."""
        user_id = id or uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO users (id, email, name, password_hash, role, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            user_id,
            email,
            name,
            password_hash,
            role,
            now,
            now,
        )
