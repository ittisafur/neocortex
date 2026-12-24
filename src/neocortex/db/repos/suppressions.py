"""Repo for the `suppressions` table (do-not-contact list).
See `infra/migrations/0016_call_compliance.sql`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import insert, select

from neocortex.db.models import Suppression
from neocortex.db.session import Database, row_to_dict

KINDS = frozenset({"phone", "email", "domain"})


class SuppressionsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def add(
        self, kind: str, value: str, *, reason: str = "", source: str = ""
    ) -> dict[str, Any]:
        """Idempotently suppress a phone (E.164), email or domain."""
        if kind not in KINDS:
            raise ValueError(f"unknown suppression kind: {kind}")
        value = value.strip().lower() if kind != "phone" else value.strip()
        if not value:
            raise ValueError("suppression value is required")
        with self._db.session() as session:
            session.execute(
                insert(Suppression)
                .prefix_with("OR IGNORE")
                .values(
                    id="sup_" + uuid.uuid4().hex,
                    kind=kind,
                    value=value,
                    reason=reason,
                    source=source,
                    created_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            row = session.scalars(
                select(Suppression).where(
                    Suppression.kind == kind, Suppression.value == value
                )
            ).first()
            assert row is not None
            return row_to_dict(row)

    async def is_suppressed(self, kind: str, value: str) -> bool:
        value = value.strip().lower() if kind != "phone" else value.strip()
        if not value:
            return False
        with self._db.session() as session:
            hit = session.scalars(
                select(Suppression.id).where(
                    Suppression.kind == kind, Suppression.value == value
                )
            ).first()
            return hit is not None
