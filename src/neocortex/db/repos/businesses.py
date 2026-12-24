"""Repo for the `businesses` table. See `infra/migrations/0003_scout.sql`
for schema.

Ported from `scout-legacy/apps/api/src/services/businesses.ts`
(`mapBusiness`/`BusinessService.list`/`.get`/`.getSources`, the last of
which actually lives in `neocortex.db.repos.business_sources` here) plus the
business-creation logic inlined in `DiscoveryService.createBusiness`
(`discovery.ts`) and the GBP-claim write in
`DiscoveryService.refreshGbpClaim` — both folded into this repo as
`create()`/`update_gbp_claim()` since neither TS method is itself a
`BusinessService` method, but the resulting SQL shape is identical.
`workspace_id` dropped entirely (see the migration header comment).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import exists, func, or_, select, update

from neocortex.db.models import Business, BusinessResearch, Campaign, CampaignLead
from neocortex.db.session import Database, row_to_dict


def _owned_by(user_id: str):
    """Desk ACL: business is reachable via a campaign owned by `user_id`."""
    return exists(
        select(CampaignLead.business_id)
        .join(Campaign, Campaign.id == CampaignLead.campaign_id)
        .where(
            CampaignLead.business_id == Business.id,
            Campaign.created_by_user_id == user_id,
        )
    )


def _list_filters(
    *,
    campaign_id: str,
    industry: str,
    country: str,
    state: str,
    q: str,
    owner_user_id: str | None,
) -> list[Any]:
    clauses: list[Any] = []
    if owner_user_id:
        clauses.append(_owned_by(owner_user_id))
    if campaign_id:
        clauses.append(
            exists(
                select(CampaignLead.business_id).where(
                    CampaignLead.business_id == Business.id,
                    CampaignLead.campaign_id == campaign_id,
                )
            )
        )
    if industry:
        clauses.append(Business.industry == industry)
    if country:
        clauses.append(Business.country == country)
    if state:
        clauses.append(Business.state == state)
    if q:
        pattern = f"%{q}%"
        clauses.append(
            or_(
                Business.name.like(pattern),
                Business.domain.like(pattern),
                Business.city.like(pattern),
            )
        )
    return clauses


class BusinessesRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list(
        self,
        *,
        campaign_id: str = "",
        industry: str = "",
        country: str = "",
        state: str = "",
        q: str = "",
        owner_user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Port of `BusinessService.list`'s filter-building: an `EXISTS`
        subquery against `campaign_leads` for `campaign_id`, plain equality
        for `industry`/`country`/`state`, and a 3-column `LIKE` search for
        `q` (name/domain/city). Returns `{"items": [...], "total": int}`,
        newest `created_at` first.

        When `owner_user_id` is set, only businesses attached to a campaign
        owned by that user are returned (desk ACL).

        Every filter is omitted from the WHERE clause entirely when its
        argument is falsy, so a skipped filter does not bind a sentinel.
        """
        clauses = _list_filters(
            campaign_id=campaign_id,
            industry=industry,
            country=country,
            state=state,
            q=q,
            owner_user_id=owner_user_id,
        )
        with self._db.session() as session:
            count_stmt = select(func.count()).select_from(Business)
            if clauses:
                count_stmt = count_stmt.where(*clauses)
            total = int(session.scalar(count_stmt) or 0)

            stmt = (
                select(Business, BusinessResearch.research_status)
                .outerjoin(
                    BusinessResearch, BusinessResearch.business_id == Business.id
                )
                .order_by(Business.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            if clauses:
                stmt = stmt.where(*clauses)
            items: list[dict[str, Any]] = []
            for business, research_status in session.execute(stmt).all():
                row = row_to_dict(business)
                row["research_status"] = research_status or ""
                items.append(row)
        return {"items": items, "total": total}

    async def facets(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        """Distinct stored `country` values and, per country, distinct
        `state` values, each with a row count (most common first). Values
        are returned exactly as stored so they work with `list()`'s
        exact-match filters. Empty countries/states are skipped."""
        stmt = (
            select(Business.country, Business.state, func.count())
            .where(Business.country != "")
            .group_by(Business.country, Business.state)
        )
        if owner_user_id:
            stmt = stmt.where(_owned_by(owner_user_id))
        with self._db.session() as session:
            rows = session.execute(stmt).all()
        country_counts: dict[str, int] = {}
        states: dict[str, list[dict[str, Any]]] = {}
        for country, state, count in rows:
            country = str(country or "")
            state = str(state or "")
            count = int(count or 0)
            country_counts[country] = country_counts.get(country, 0) + count
            bucket = states.setdefault(country, [])
            if state:
                bucket.append({"state": state, "count": count})
        for bucket in states.values():
            bucket.sort(key=lambda s: (-s["count"], s["state"]))
        countries = [
            {"country": c, "count": n}
            for c, n in sorted(country_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        return {"countries": countries, "states": states}

    async def get(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(Business).where(Business.id == business_id)
            ).first()
            return row_to_dict(row) if row is not None else None

    async def accessible(
        self,
        business_id: str,
        *,
        user_id: str | None,
        unrestricted: bool,
    ) -> dict[str, Any] | None:
        """Return the business if it exists and the viewer may see it."""
        business = await self.get(business_id)
        if business is None:
            return None
        if unrestricted:
            return business
        if not user_id:
            return None
        with self._db.session() as session:
            linked = session.scalar(
                select(Business.id).where(Business.id == business_id, _owned_by(user_id))
            )
        return business if linked else None

    async def create(
        self,
        *,
        name: str,
        legal_name: str = "",
        domain: str = "",
        website_url: str = "",
        industry: str = "",
        description: str = "",
        country: str = "",
        state: str = "",
        city: str = "",
        postal_code: str = "",
        address: str = "",
        latitude: float = 0,
        longitude: float = 0,
        phone: str = "",
        google_place_id: str = "",
        apollo_org_id: str = "",
        employee_count: int = 0,
        business_status: str = "",
        google_maps_uri: str = "",
        rating: float = 0,
        review_count: int = 0,
        photo_count: int = 0,
        source: str = "manual",
        lifecycle_status: str = "discovered",
    ) -> dict[str, Any]:
        """Insert a new business row. `gbp_claim_status`/`gbp_claim_checked_at`/
        `gbp_claim_raw_snippet` all start `""` — they're only ever set via
        `update_gbp_claim()`, mirroring `createBusiness` in `discovery.ts`,
        which always inserts those three as `null` and relies on the
        immediately-following `refreshGbpClaim` call to fill them in.
        Returns the created row via `get()`.
        """
        business_id = "biz_" + uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                Business(
                    id=business_id,
                    name=name,
                    legal_name=legal_name,
                    domain=domain,
                    website_url=website_url,
                    industry=industry,
                    description=description,
                    country=country,
                    state=state,
                    city=city,
                    postal_code=postal_code,
                    address=address,
                    latitude=latitude,
                    longitude=longitude,
                    phone=phone,
                    google_place_id=google_place_id,
                    apollo_org_id=apollo_org_id,
                    employee_count=employee_count,
                    business_status=business_status,
                    google_maps_uri=google_maps_uri,
                    rating=rating,
                    review_count=review_count,
                    photo_count=photo_count,
                    gbp_claim_status="",
                    gbp_claim_checked_at="",
                    gbp_claim_raw_snippet="",
                    source=source,
                    lifecycle_status=lifecycle_status,
                    created_at=now,
                    updated_at=now,
                )
            )
        created = await self.get(business_id)
        assert created is not None  # just inserted; must exist
        return created

    async def update_gbp_claim(
        self,
        business_id: str,
        *,
        claim_status: str,
        snippet: str,
        business_status: str = "",
        google_maps_uri: str = "",
        rating: float = 0,
        review_count: int = 0,
        photo_count: int = 0,
    ) -> None:
        """Port of the `UPDATE businesses SET ...` call at the end of
        `DiscoveryService.refreshGbpClaim`. `gbp_claim_checked_at` is
        always stamped to "now" by this method (the TS does the same with
        its local `ts` const) — callers never pass it in directly.
        """
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(Business)
                .where(Business.id == business_id)
                .values(
                    business_status=business_status,
                    google_maps_uri=google_maps_uri,
                    rating=rating,
                    review_count=review_count,
                    photo_count=photo_count,
                    gbp_claim_status=claim_status,
                    gbp_claim_checked_at=now,
                    gbp_claim_raw_snippet=snippet,
                    updated_at=now,
                )
            )

    async def set_lifecycle_status(self, business_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(Business)
                .where(Business.id == business_id)
                .values(lifecycle_status=status, updated_at=now)
            )

    async def list_existing_for_dedupe(self) -> list[dict[str, Any]]:
        """The minimal row shape `neocortex.scout.dedupe.find_duplicate_business_id`'s
        `existing` param needs, for the WHOLE table — mirrors
        `DiscoveryService.runCampaignDiscovery`'s one-time
        `this.db.select({...}).from(businesses)` call (no `WHERE` at all,
        since there's no `workspace_id` to scope by here; see the migration
        header comment). Fine at current scale, same as the TS original.
        """
        with self._db.session() as session:
            rows = session.execute(
                select(
                    Business.id,
                    Business.google_place_id,
                    Business.domain,
                    Business.phone,
                    Business.name,
                    Business.address,
                )
            ).all()
            return [
                {
                    "id": row.id,
                    "google_place_id": row.google_place_id,
                    "domain": row.domain,
                    "phone": row.phone,
                    "name": row.name,
                    "address": row.address,
                }
                for row in rows
            ]
