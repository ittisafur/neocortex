"""Repo for the `company_profiles` table. See `infra/migrations/0002_atlas.sql`
for schema.

Ported from `atlas-legacy/src/db/profiles.ts` (`mapProfile`/`createProfile`/
`updateProfile`/`deleteProfile`), adapted to this schema's "never NULL"
convention (every optional column is `NOT NULL DEFAULT ''`/`DEFAULT 0`, see
the migration's header comment and `neocortex.db.d1`'s `D1Error` docstring) —
so every optional parameter here defaults to `""`/`[]`, never `None`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from neocortex.db.d1 import D1
from neocortex.db.models import CompanyProfile, Icp, KnowledgeChunk, KnowledgeDocument
from neocortex.db.session import Database, as_database, row_to_dict
from neocortex.knowledge.schemas import (
    DEFAULT_PROFILE_KIND,
    PROFILE_KINDS,
    normalize_kind,
    parse_stored_json_list,
)

# Columns whose DB storage is a JSON-encoded string (`<name>_json`) but whose
# public dict shape (returned to callers / serialized in HTTP responses) is
# the parsed Python list/dict under the bare name, e.g. `services_json` in
# the DB -> `services` in the dict this repo returns. Mirrors `mapProfile`
# in profiles.ts, which does the same `services_json` -> `services` rename.
_JSON_FIELDS = (
    "services",
    "faqs",
    "qualification_questions",
    "objection_responses",
)

# Plain string columns that accept a partial-update override in `update()`.
_STRING_FIELDS = (
    "name",
    "description",
    "service_areas",
    "pricing",
    "hours",
    "guarantees",
    "benefits",
    "booking_rules",
    "prohibited_claims",
    "sales_tone",
    "escalation_phone",
    "escalation_email",
    "website_url",
    "kind",
)


def bind_database(db: Any) -> Database:
    """Accept `Database`, `D1`, a raw binding, or a sqlite test fake with `_conn`.

    Kept until scout `FakeD1` exposes `sqlalchemy_engine`. Bindings that
    implement `prepare()` keep the production D1 dialect.
    """
    target = db._db if isinstance(db, D1) else db
    if (
        not isinstance(target, Database)
        and not isinstance(target, Engine)
        and getattr(target, "sqlalchemy_engine", None) is None
        and getattr(target, "_conn", None) is not None
        and getattr(target, "prepare", None) is None
    ):
        conn = target._conn
        engine = create_engine(
            "sqlite://",
            creator=lambda: conn,
            poolclass=StaticPool,
            isolation_level="AUTOCOMMIT",
            hide_parameters=True,
        )
        engine.dialect.insert_returning = False
        engine.dialect.update_returning = False
        engine.dialect.delete_returning = False
        engine.dialect.use_insertmanyvalues = False
        target.sqlalchemy_engine = engine
    return as_database(db)


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw `company_profiles` row into the public dict shape:
    `<field>_json` columns are parsed into `<field>` keys holding real
    Python lists/dicts, and the raw `_json` keys are dropped."""
    mapped = dict(row)
    for field in _JSON_FIELDS:
        raw = mapped.pop(f"{field}_json", "[]")
        mapped[field] = parse_stored_json_list(raw)
    mapped["kind"] = normalize_kind(mapped.get("kind")) or DEFAULT_PROFILE_KIND
    return mapped


def _profile_dict(row: CompanyProfile) -> dict[str, Any]:
    return _map_row(row_to_dict(row))


class ProfilesRepo:
    def __init__(self, db: Any) -> None:
        self._db = bind_database(db)

    async def list(self) -> list[dict[str, Any]]:
        """All profiles, newest `updated_at` first."""
        with self._db.session() as session:
            rows = session.scalars(
                select(CompanyProfile).order_by(CompanyProfile.updated_at.desc())
            ).all()
            return [_profile_dict(row) for row in rows]

    async def get(self, profile_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(CompanyProfile).where(CompanyProfile.id == profile_id)
            ).first()
            return _profile_dict(row) if row is not None else None

    async def create(
        self,
        *,
        name: str,
        description: str = "",
        service_areas: str = "",
        pricing: str = "",
        hours: str = "",
        guarantees: str = "",
        benefits: str = "",
        booking_rules: str = "",
        prohibited_claims: str = "",
        sales_tone: str = "",
        services: list | None = None,
        faqs: list | None = None,
        qualification_questions: list | None = None,
        objection_responses: list | None = None,
        escalation_phone: str = "",
        escalation_email: str = "",
        website_url: str = "",
        kind: str = DEFAULT_PROFILE_KIND,
    ) -> dict[str, Any]:
        """Insert a new profile and return the created row via `get()`."""
        profile_id = "prof_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                CompanyProfile(
                    id=profile_id,
                    name=name,
                    description=description,
                    service_areas=service_areas,
                    pricing=pricing,
                    hours=hours,
                    guarantees=guarantees,
                    benefits=benefits,
                    booking_rules=booking_rules,
                    prohibited_claims=prohibited_claims,
                    sales_tone=sales_tone,
                    services_json=json.dumps(services or []),
                    faqs_json=json.dumps(faqs or []),
                    qualification_questions_json=json.dumps(
                        qualification_questions or []
                    ),
                    objection_responses_json=json.dumps(objection_responses or []),
                    escalation_phone=escalation_phone,
                    escalation_email=escalation_email,
                    website_url=website_url,
                    kind=kind,
                    created_at=now,
                    updated_at=now,
                )
            )
        created = await self.get(profile_id)
        assert created is not None  # just inserted; must exist
        return created

    async def update(self, profile_id: str, **patch: Any) -> dict[str, Any] | None:
        """Partial update: any field not present in `patch` keeps its
        existing DB value (mirrors `updateProfile` in profiles.ts, which
        uses `??` against the existing row for the same purpose). List/dict
        fields passed in `patch` are re-serialized to their `_json` column.
        Returns None if the profile doesn't exist.
        """
        existing = await self.get(profile_id)
        if existing is None:
            return None

        merged_strings = {
            field: patch.get(field, existing[field]) for field in _STRING_FIELDS
        }
        merged_json = {
            field: patch.get(field, existing[field]) for field in _JSON_FIELDS
        }
        now = datetime.now(timezone.utc).isoformat()

        with self._db.session() as session:
            session.execute(
                update(CompanyProfile)
                .where(CompanyProfile.id == profile_id)
                .values(
                    name=merged_strings["name"],
                    description=merged_strings["description"],
                    service_areas=merged_strings["service_areas"],
                    pricing=merged_strings["pricing"],
                    hours=merged_strings["hours"],
                    guarantees=merged_strings["guarantees"],
                    benefits=merged_strings["benefits"],
                    booking_rules=merged_strings["booking_rules"],
                    prohibited_claims=merged_strings["prohibited_claims"],
                    sales_tone=merged_strings["sales_tone"],
                    services_json=json.dumps(merged_json["services"]),
                    faqs_json=json.dumps(merged_json["faqs"]),
                    qualification_questions_json=json.dumps(
                        merged_json["qualification_questions"]
                    ),
                    objection_responses_json=json.dumps(
                        merged_json["objection_responses"]
                    ),
                    escalation_phone=merged_strings["escalation_phone"],
                    escalation_email=merged_strings["escalation_email"],
                    website_url=merged_strings["website_url"],
                    kind=merged_strings["kind"],
                    updated_at=now,
                )
            )
        return await self.get(profile_id)

    async def delete(self, profile_id: str) -> bool:
        """Delete a profile and its dependent rows. Returns False if the
        profile didn't exist, True if it was deleted.

        D1 (SQLite) enforces `ON DELETE CASCADE` by default, so deleting
        just the `company_profiles` row should already cascade to
        `knowledge_documents`, `knowledge_chunks`, and `icps` via the
        foreign keys declared in the migration. We do the manual multi-
        statement delete anyway, matching `deleteProfile` in profiles.ts
        1:1: it's a cheap safety net if FK enforcement is ever off for a
        given D1 connection/session, costs nothing extra on the happy path
        (the cascade just finds nothing left to delete), and keeps this
        repo's behavior identical and easy to reason about regardless of
        D1's FK-enforcement default in any given environment.
        """
        existing = await self.get(profile_id)
        if existing is None:
            return False
        with self._db.session() as session:
            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.profile_id == profile_id)
            )
            session.execute(
                delete(KnowledgeDocument).where(
                    KnowledgeDocument.profile_id == profile_id
                )
            )
            session.execute(delete(Icp).where(Icp.profile_id == profile_id))
            session.execute(
                delete(CompanyProfile).where(CompanyProfile.id == profile_id)
            )
        return True


__all__ = [
    "DEFAULT_PROFILE_KIND",
    "PROFILE_KINDS",
    "ProfilesRepo",
    "bind_database",
    "normalize_kind",
]
