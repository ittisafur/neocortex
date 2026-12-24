"""Repo for the `business_research` table. See `infra/migrations/0003_scout.sql`
for schema.

Ported from `ResearchService.getByBusinessId` and the existing-then-update-
or-insert branch at the end of `ResearchService.runResearch` in
`scout-legacy/apps/api/src/services/research.ts` (both the success path's
full-field `.set(payload)`/insert, and the catch block's partial
`.set({researchStatus: "FAILED", ...})` update against an existing row).

`upsert()` is a genuine partial merge, not a full-row replace: any column
not present in `**fields` keeps its existing DB value when a row already
exists (same `??`-against-existing-row intent as
`neocortex.db.repos.profiles.ProfilesRepo.update`), and falls back to this
module's own defaults only when INSERTing a brand-new row. This matters
because `research.py`'s failure path intentionally updates only
`research_status`/`research_summary` on an existing row — mirroring the TS
catch block's 3-field `.set(...)` — and must NOT clobber a prior
successful research snapshot's scores/signals back to zero.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from neocortex.db.models import BusinessResearch
from neocortex.db.session import Database, row_to_dict

# All `business_research` columns this repo manages via `**fields`, in the
# exact order they're written to the INSERT/UPDATE statements below. `id`,
# `business_id`, `created_at`, `updated_at` are handled separately by this
# repo itself, not accepted as `**fields` keys.
_FIELDS = (
    "website_status",
    "website_title",
    "website_technology",
    "ssl_enabled",
    "mobile_score",
    "performance_score",
    "seo_score",
    "conversion_score",
    "lead_capture_score",
    "technical_score",
    "has_contact_form",
    "has_booking",
    "has_chat",
    "has_online_payment",
    "has_analytics",
    "has_social_links",
    "has_phone_cta",
    "has_email_cta",
    "has_google_profile",
    "signals_json",
    "evidence_json",
    "pages_json",
    "research_summary",
    "content_hash",
    "research_status",
    "researched_at",
)

# D1-storage booleans (INTEGER 0/1, never a Python bool bound directly —
# not strictly required by the "never None" rule, but matches this
# migration's own INTEGER-for-booleans convention literally).
_BOOL_FIELDS = frozenset(
    {
        "ssl_enabled",
        "has_contact_form",
        "has_booking",
        "has_chat",
        "has_online_payment",
        "has_analytics",
        "has_social_links",
        "has_phone_cta",
        "has_google_profile",
        "has_email_cta",
    }
)

# Defaults used ONLY when inserting a brand-new row and a given field
# wasn't passed in `**fields` — mirrors the migration's own column
# defaults (`research_status` defaults to 'pending' there too, though in
# practice every caller in this phase always passes a terminal status).
_DEFAULTS: dict[str, Any] = {
    "website_status": "",
    "website_title": "",
    "website_technology": "",
    "ssl_enabled": False,
    "mobile_score": 0,
    "performance_score": 0,
    "seo_score": 0,
    "conversion_score": 0,
    "lead_capture_score": 0,
    "technical_score": 0,
    "has_contact_form": False,
    "has_booking": False,
    "has_chat": False,
    "has_online_payment": False,
    "has_analytics": False,
    "has_social_links": False,
    "has_phone_cta": False,
    "has_email_cta": False,
    "has_google_profile": False,
    "signals_json": "{}",
    "evidence_json": "[]",
    "pages_json": "[]",
    "research_summary": "",
    "content_hash": "",
    "research_status": "pending",
    "researched_at": "",
}


def _coerce(field: str, value: Any) -> Any:
    if field in _BOOL_FIELDS:
        return 1 if value else 0
    return value


class BusinessResearchRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(BusinessResearch).where(
                    BusinessResearch.business_id == business_id
                )
            ).first()
            return row_to_dict(row) if row is not None else None

    async def upsert(self, business_id: str, **fields: Any) -> None:
        """Insert a new `business_research` row for `business_id` if one
        doesn't exist yet, otherwise partially update the existing row —
        see this module's docstring for why "partial" matters here.
        """
        now = datetime.now(timezone.utc).isoformat()
        existing = await self.get_by_business_id(business_id)

        if existing is not None:
            merged = {
                field: _coerce(field, fields.get(field, existing.get(field, _DEFAULTS[field])))
                for field in _FIELDS
            }
            with self._db.session() as session:
                session.execute(
                    update(BusinessResearch)
                    .where(BusinessResearch.business_id == business_id)
                    .values(**merged, updated_at=now)
                )
            return

        values = {field: _coerce(field, fields.get(field, _DEFAULTS[field])) for field in _FIELDS}
        research_id = "res_" + uuid.uuid4().hex
        with self._db.session() as session:
            session.add(
                BusinessResearch(
                    id=research_id,
                    business_id=business_id,
                    created_at=now,
                    updated_at=now,
                    **values,
                )
            )
