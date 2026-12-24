"""Repo for the `sessions` table. See `infra/migrations/0001_init.sql` for schema."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select

from neocortex.db.models import Session as SessionRow
from neocortex.db.session import Database, row_to_dict


class SessionsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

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

        `ip_address`/`user_agent` default to "": that is the schema
        convention, and NULL must not be written.
        """
        session_id = id or uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                SessionRow(
                    id=session_id,
                    user_id=user_id,
                    token=token,
                    expires_at=expires_at,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    created_at=now,
                )
            )

    async def get_by_token(self, token: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(SessionRow).where(SessionRow.token == token)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def delete_by_token(self, token: str) -> None:
        with self._db.session() as session:
            session.execute(delete(SessionRow).where(SessionRow.token == token))

    async def delete_by_user_id(self, user_id: str) -> None:
        """Revoke every session of a user (role/password change, etc.)."""
        with self._db.session() as session:
            session.execute(delete(SessionRow).where(SessionRow.user_id == user_id))
