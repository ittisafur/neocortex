"""Repo for the `users` table. See `infra/migrations/0001_init.sql` + `0007_rbac_demo.sql`."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.auth.roles import normalize_email
from neocortex.db.d1 import D1


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    """Strip password_hash before returning a user over HTTP."""
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user.get("name", ""),
        "role": user.get("role", "operator"),
        "expires_at": user.get("expires_at", ""),
        "created_at": user.get("created_at", ""),
    }


class UsersRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def count(self) -> int:
        row = await self._db.first("SELECT COUNT(*) AS n FROM users")
        return int(row["n"]) if row else 0

    async def get_by_email(self, email: str) -> dict[str, Any] | None:
        """Case-insensitive lookup, so `Foo@x.com` and `foo@x.com` are one user."""
        return await self._db.first(
            "SELECT * FROM users WHERE lower(email) = lower(?)",
            normalize_email(email),
        )

    async def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        return await self._db.first("SELECT * FROM users WHERE id = ?", user_id)

    async def list_all(self) -> list[dict[str, Any]]:
        return await self._db.all("SELECT * FROM users ORDER BY created_at DESC")

    async def delete_by_id(self, user_id: str) -> None:
        await self._db.run("DELETE FROM users WHERE id = ?", user_id)

    async def list_expired_demos(self, now_iso: str) -> list[dict[str, Any]]:
        return await self._db.all(
            """
            SELECT * FROM users
            WHERE role = 'demo'
              AND expires_at != ''
              AND expires_at <= ?
            """,
            now_iso,
        )

    async def create(
        self,
        *,
        id: str | None = None,
        email: str,
        name: str = "",
        password_hash: str,
        role: str = "operator",
        expires_at: str = "",
    ) -> None:
        """Insert a new user row. Generates a uuid4 hex id if `id` is not given.

        The email is stored normalized (trimmed, lowercased).
        """
        user_id = id or uuid.uuid4().hex
        email = normalize_email(email)
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            """
            INSERT INTO users (
                id, email, name, password_hash, role, expires_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            user_id,
            email,
            name,
            password_hash,
            role,
            expires_at,
            now,
            now,
        )

    async def set_role(self, user_id: str, role: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
            role,
            now,
            user_id,
        )

    async def set_password_hash(self, user_id: str, password_hash: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            password_hash,
            now,
            user_id,
        )
