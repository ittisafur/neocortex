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

from neocortex.db.d1 import D1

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

# What kind of seller a profile describes (`0013_profile_kind.sql`). Prompts
# use it to choose "I" (freelancer) vs "we / our team" (agency) framing.
PROFILE_KINDS = ("freelancer", "agency")
DEFAULT_PROFILE_KIND = "freelancer"


def normalize_kind(value: Any) -> str | None:
    """Return the canonical kind for `value`, or None if it isn't one of
    `PROFILE_KINDS` (case/whitespace-insensitive)."""
    if not isinstance(value, str):
        return None
    kind = value.strip().lower()
    return kind if kind in PROFILE_KINDS else None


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


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw `company_profiles` row into the public dict shape:
    `<field>_json` columns are parsed into `<field>` keys holding real
    Python lists/dicts, and the raw `_json` keys are dropped."""
    mapped = dict(row)
    for field in _JSON_FIELDS:
        raw = mapped.pop(f"{field}_json", "[]")
        mapped[field] = json.loads(raw) if raw else []
    mapped["kind"] = normalize_kind(mapped.get("kind")) or DEFAULT_PROFILE_KIND
    return mapped


class ProfilesRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list(self) -> list[dict[str, Any]]:
        """All profiles, newest `updated_at` first."""
        rows = await self._db.all(
            "SELECT * FROM company_profiles ORDER BY updated_at DESC"
        )
        return [_map_row(row) for row in rows]

    async def get(self, profile_id: str) -> dict[str, Any] | None:
        row = await self._db.first(
            "SELECT * FROM company_profiles WHERE id = ?", profile_id
        )
        return _map_row(row) if row else None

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
        await self._db.run(
            """
            INSERT INTO company_profiles (
                id, name, description, service_areas, pricing, hours, guarantees,
                benefits, booking_rules, prohibited_claims, sales_tone,
                services_json, faqs_json, qualification_questions_json,
                objection_responses_json, escalation_phone, escalation_email,
                website_url, kind, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            profile_id,
            name,
            description,
            service_areas,
            pricing,
            hours,
            guarantees,
            benefits,
            booking_rules,
            prohibited_claims,
            sales_tone,
            json.dumps(services or []),
            json.dumps(faqs or []),
            json.dumps(qualification_questions or []),
            json.dumps(objection_responses or []),
            escalation_phone,
            escalation_email,
            website_url,
            kind,
            now,
            now,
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

        await self._db.run(
            """
            UPDATE company_profiles SET
                name = ?, description = ?, service_areas = ?, pricing = ?, hours = ?,
                guarantees = ?, benefits = ?, booking_rules = ?, prohibited_claims = ?,
                sales_tone = ?, services_json = ?, faqs_json = ?,
                qualification_questions_json = ?, objection_responses_json = ?,
                escalation_phone = ?, escalation_email = ?, website_url = ?,
                kind = ?, updated_at = ?
            WHERE id = ?
            """,
            merged_strings["name"],
            merged_strings["description"],
            merged_strings["service_areas"],
            merged_strings["pricing"],
            merged_strings["hours"],
            merged_strings["guarantees"],
            merged_strings["benefits"],
            merged_strings["booking_rules"],
            merged_strings["prohibited_claims"],
            merged_strings["sales_tone"],
            json.dumps(merged_json["services"]),
            json.dumps(merged_json["faqs"]),
            json.dumps(merged_json["qualification_questions"]),
            json.dumps(merged_json["objection_responses"]),
            merged_strings["escalation_phone"],
            merged_strings["escalation_email"],
            merged_strings["website_url"],
            merged_strings["kind"],
            now,
            profile_id,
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
        await self._db.run(
            "DELETE FROM knowledge_chunks WHERE profile_id = ?", profile_id
        )
        await self._db.run(
            "DELETE FROM knowledge_documents WHERE profile_id = ?", profile_id
        )
        await self._db.run("DELETE FROM icps WHERE profile_id = ?", profile_id)
        await self._db.run(
            "DELETE FROM company_profiles WHERE id = ?", profile_id
        )
        return True
