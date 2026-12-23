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

from neocortex.db.d1 import D1

# Desk ACL: business is reachable via a campaign owned by `created_by_user_id`.
_OWNER_EXISTS = (
    "EXISTS ("
    "SELECT 1 FROM campaign_leads cl "
    "JOIN campaigns c ON c.id = cl.campaign_id "
    "WHERE cl.business_id = businesses.id AND c.created_by_user_id = ?"
    ")"
)


class BusinessesRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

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

        Every filter is omitted from the WHERE clause entirely (not bound
        as a `?` param at all) when its argument is falsy — this repo's D1
        wrapper raises on any `None` bind param (see `neocortex.db.d1`), and
        there's no "match everything" value to bind for a skipped filter
        anyway, so building the SQL text conditionally is both correct and
        simpler than binding sentinel values.
        """
        clauses: list[str] = []
        params: list[Any] = []

        if owner_user_id:
            clauses.append(_OWNER_EXISTS)
            params.append(owner_user_id)
        if campaign_id:
            clauses.append(
                "EXISTS (SELECT 1 FROM campaign_leads cl "
                "WHERE cl.business_id = businesses.id AND cl.campaign_id = ?)"
            )
            params.append(campaign_id)
        if industry:
            clauses.append("industry = ?")
            params.append(industry)
        if country:
            clauses.append("country = ?")
            params.append(country)
        if state:
            clauses.append("state = ?")
            params.append(state)
        if q:
            pattern = f"%{q}%"
            clauses.append("(name LIKE ? OR domain LIKE ? OR city LIKE ?)")
            params.extend([pattern, pattern, pattern])

        where_sql = " AND ".join(clauses) if clauses else "1 = 1"

        total_row = await self._db.first(
            f"SELECT COUNT(*) AS c FROM businesses WHERE {where_sql}", *params
        )
        total = int(total_row["c"]) if total_row else 0

        rows = await self._db.all(
            "SELECT businesses.*, "
            "COALESCE(business_research.research_status, '') AS research_status "
            "FROM businesses "
            "LEFT JOIN business_research "
            "ON business_research.business_id = businesses.id "
            f"WHERE {where_sql} "
            "ORDER BY businesses.created_at DESC LIMIT ? OFFSET ?",
            *params,
            limit,
            offset,
        )
        return {"items": rows, "total": total}

    async def facets(self, *, owner_user_id: str | None = None) -> dict[str, Any]:
        """Distinct stored `country` values and, per country, distinct
        `state` values, each with a row count (most common first). Values
        are returned exactly as stored so they work with `list()`'s
        exact-match filters. Empty countries/states are skipped."""
        where_sql = "country != ''"
        params: list[Any] = []
        if owner_user_id:
            where_sql += f" AND {_OWNER_EXISTS}"
            params.append(owner_user_id)
        rows = await self._db.all(
            "SELECT country, state, COUNT(*) AS c FROM businesses "
            f"WHERE {where_sql} GROUP BY country, state",
            *params,
        )
        country_counts: dict[str, int] = {}
        states: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            country = str(row.get("country") or "")
            state = str(row.get("state") or "")
            count = int(row.get("c") or 0)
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
        return await self._db.first("SELECT * FROM businesses WHERE id = ?", business_id)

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
        linked = await self._db.first(
            f"SELECT 1 AS ok FROM businesses WHERE id = ? AND {_OWNER_EXISTS}",
            business_id,
            user_id,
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
        await self._db.run(
            """
            INSERT INTO businesses (
                id, name, legal_name, domain, website_url, industry, description,
                country, state, city, postal_code, address, latitude, longitude,
                phone, google_place_id, apollo_org_id, employee_count,
                business_status, google_maps_uri, rating, review_count, photo_count,
                gbp_claim_status, gbp_claim_checked_at, gbp_claim_raw_snippet,
                source, lifecycle_status, created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                '', '', '', ?, ?, ?, ?
            )
            """,
            business_id,
            name,
            legal_name,
            domain,
            website_url,
            industry,
            description,
            country,
            state,
            city,
            postal_code,
            address,
            latitude,
            longitude,
            phone,
            google_place_id,
            apollo_org_id,
            employee_count,
            business_status,
            google_maps_uri,
            rating,
            review_count,
            photo_count,
            source,
            lifecycle_status,
            now,
            now,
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
        await self._db.run(
            """
            UPDATE businesses SET
                business_status = ?, google_maps_uri = ?, rating = ?,
                review_count = ?, photo_count = ?, gbp_claim_status = ?,
                gbp_claim_checked_at = ?, gbp_claim_raw_snippet = ?, updated_at = ?
            WHERE id = ?
            """,
            business_status,
            google_maps_uri,
            rating,
            review_count,
            photo_count,
            claim_status,
            now,
            snippet,
            now,
            business_id,
        )

    async def set_lifecycle_status(self, business_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE businesses SET lifecycle_status = ?, updated_at = ? WHERE id = ?",
            status,
            now,
            business_id,
        )

    async def list_existing_for_dedupe(self) -> list[dict[str, Any]]:
        """The minimal row shape `neocortex.scout.dedupe.find_duplicate_business_id`'s
        `existing` param needs, for the WHOLE table — mirrors
        `DiscoveryService.runCampaignDiscovery`'s one-time
        `this.db.select({...}).from(businesses)` call (no `WHERE` at all,
        since there's no `workspace_id` to scope by here; see the migration
        header comment). Fine at current scale, same as the TS original.
        """
        return await self._db.all(
            "SELECT id, google_place_id, domain, phone, name, address FROM businesses"
        )
