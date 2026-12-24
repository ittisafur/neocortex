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

from sqlalchemy import func, select, update

from neocortex.db.models import Icp
from neocortex.db.repos.profiles import bind_database
from neocortex.db.session import row_to_dict
from neocortex.knowledge.schemas import VALID_ICP_STATUSES, parse_stored_icp

VALID_STATUSES = VALID_ICP_STATUSES


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw `icps` row into the public dict shape: `icp_json` is
    parsed into an `icp` key holding a real Python dict; the raw `icp_json`
    key is dropped."""
    mapped = dict(row)
    raw = mapped.pop("icp_json", "{}")
    mapped["icp"] = parse_stored_icp(raw)
    return mapped


def _icp_dict(row: Icp) -> dict[str, Any]:
    return _map_row(row_to_dict(row))


class IcpsRepo:
    def __init__(self, db: Any) -> None:
        self._db = bind_database(db)

    async def list(self, profile_id: str = "") -> list[dict[str, Any]]:
        """All icps, optionally filtered by `profile_id`. Newest version
        first within a profile when filtered; newest `updated_at` first
        otherwise (mirrors `listIcps` in icps.ts).
        """
        with self._db.session() as session:
            stmt = select(Icp)
            if profile_id:
                stmt = stmt.where(Icp.profile_id == profile_id).order_by(
                    Icp.version.desc(), Icp.updated_at.desc()
                )
            else:
                stmt = stmt.order_by(Icp.updated_at.desc())
            rows = session.scalars(stmt).all()
            return [_icp_dict(row) for row in rows]

    async def get(self, icp_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(select(Icp).where(Icp.id == icp_id)).first()
            return _icp_dict(row) if row is not None else None

    async def _next_version(self, profile_id: str) -> int:
        with self._db.session() as session:
            max_v = session.scalar(
                select(func.max(Icp.version)).where(Icp.profile_id == profile_id)
            )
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
        with self._db.session() as session:
            session.add(
                Icp(
                    id=icp_id,
                    profile_id=profile_id,
                    version=version,
                    status="draft",
                    title=title,
                    prompt=prompt,
                    icp_json=json.dumps(icp),
                    approved_at="",
                    created_at=now,
                    updated_at=now,
                )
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
        values: dict[str, Any] = {"status": status, "updated_at": now}
        if status == "approved":
            values["approved_at"] = now
        with self._db.session() as session:
            session.execute(update(Icp).where(Icp.id == icp_id).values(**values))
        return await self.get(icp_id)
