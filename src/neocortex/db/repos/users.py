"""Repo for the `users` table. See `infra/migrations/0001_init.sql` + `0007_rbac_demo.sql`."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, delete, func, select, update

from neocortex.auth.roles import normalize_email
from neocortex.db.models import User
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.session import Database, row_to_dict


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
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def count(self) -> int:
        with self._db.session() as session:
            n = session.scalar(select(func.count()).select_from(User))
            return int(n or 0)

    async def get_by_email(self, email: str) -> dict[str, Any] | None:
        """Case-insensitive lookup, so `Foo@x.com` and `foo@x.com` are one user.

        Deterministic even if case-variant duplicates exist (legacy rows from
        before normalization / migration 0009): a row whose stored email equals
        the normalized address wins, then the oldest row.
        """
        normalized = normalize_email(email)
        with self._db.session() as session:
            row = session.scalars(
                select(User)
                .where(func.lower(User.email) == normalized)
                .order_by(
                    case((User.email == normalized, 1), else_=0).desc(),
                    User.created_at.asc(),
                )
                .limit(1)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(select(User).where(User.id == user_id)).first()
            return row_to_dict(row) if row is not None else None

    async def list_all(self) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(select(User).order_by(User.created_at.desc())).all()
            return [row_to_dict(row) for row in rows]

    async def delete_by_id(self, user_id: str) -> None:
        with self._db.session() as session:
            session.execute(delete(User).where(User.id == user_id))

    async def list_expired_demos(self, now_iso: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(User).where(
                    User.role == "demo",
                    User.expires_at != "",
                    User.expires_at <= now_iso,
                )
            ).all()
            return [row_to_dict(row) for row in rows]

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
        with self._db.session() as session:
            session.add(
                User(
                    id=user_id,
                    email=email,
                    name=name,
                    password_hash=password_hash,
                    role=role,
                    expires_at=expires_at,
                    created_at=now,
                    updated_at=now,
                )
            )

    async def set_role(self, user_id: str, role: str) -> None:
        """Change a user's role and revoke all of their sessions."""
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(User)
                .where(User.id == user_id)
                .values(role=role, updated_at=now)
            )
        await SessionsRepo(self._db).delete_by_user_id(user_id)

    async def set_password_hash(self, user_id: str, password_hash: str) -> None:
        """Change a user's password hash and revoke all of their sessions."""
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(User)
                .where(User.id == user_id)
                .values(password_hash=password_hash, updated_at=now)
            )
        await SessionsRepo(self._db).delete_by_user_id(user_id)
