"""Campaign-driven lead discovery orchestration.

Ported from `DiscoveryService.runCampaignDiscovery` in
`scout-legacy/apps/api/src/services/discovery.ts` — logic only, not
syntax. Deliberate deviations from the TS, all per the Scout-vertical
architecture decisions already made for neocortex:

  - No `workspaceId` anywhere (single-tenant; see
    `infra/migrations/0003_scout.sql`'s header comment).
  - No Cloudflare Queues: the TS's `createJobService`/`jobService.markRunning
    /updateProgress/markCompleted/markFailed` progress-reporting calls are
    NOT ported — this repo's generic `jobs` table has no progress column,
    and `job_id` is accepted here purely so the signature matches the
    calling convention end-to-end (and for any future logging use), but
    this function never writes to the `jobs` table itself. Job
    status/lifecycle is entirely owned by the generic `neocortex.jobs`
    harness + the native Cloudflare Workflow status machinery that wraps
    this function (`GET /api/jobs/{id}`'s `_live_workflow_status` polling)
    — same division of responsibility `process_document` has relative to
    the `jobs` table in `neocortex.knowledge.ingestion` (it never touches
    `jobs` either; only its OWN domain table, `knowledge_documents`).
  - `enqueueResearchIfWebsite`'s queue-send is replaced with a direct
    in-process call to `neocortex.scout.research.run_business_research`
    (no Queues in this repo at all) — still best-effort / exception-
    swallowing per business, matching the TS's try/catch-and-warn.
  - `recordUsage` (provider_usage tracking) is not ported: no caller reads
    `provider_usage` anywhere in this phase, and the table itself is
    workspace-scoped in the original schema in a way that doesn't carry
    over cleanly — flagged as a Phase 2b nice-to-have, not a requirement
    of this phase's spec.

On any exception (including "campaign not found"), this function lets it
propagate — the Workflow step wrapper (`DiscoveryWorkflow`, reported
separately for `src/entry.py`) does NOT catch it, so a raised exception
here surfaces as the Workflow instance's own `errored` status and
`src/entry.py` records the job as failed. Nothing in this module calls
`JobsRepo.update_status` directly.
"""

from __future__ import annotations

import asyncio
import math
from typing import Any

from neocortex.db.repos.business_sources import BusinessSourcesRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.session import Database
from neocortex.obs import error_text, log_error, log_event
from neocortex.scout.pipeline_schemas import DISCOVERY_CANDIDATE_ADAPTER
from neocortex.scout.dedupe import find_duplicate_business_id
from neocortex.scout.free_tier import FREE_TIERS, REFUSED, secret, void_rejected
from neocortex.scout.gbp_claim import infer_claim_from_places_signals, scrape_gbp_claim_status
from neocortex.scout.normalize import normalize_domain, normalize_phone
from neocortex.scout.providers.google_places import GooglePlacesProvider, MockDiscoveryProvider

# Pace Maps HTML fetches to avoid 429 bursts during batch discovery — same
# interval the TS used (`setTimeout(r, 1200)` in `refreshGbpClaim`).
_GBP_CLAIM_PACE_SECONDS = 1.2

# Mock provider's synthetic-id prefix (see
# `scout-legacy/apps/api/src/providers/discovery/mock-discovery-provider.ts`
# — `providerRecordId: \`mock_places_${slug}\``). Businesses discovered via
# the mock provider never get a real GBP claim check.
_MOCK_PROVIDER_RECORD_PREFIX = "mock_places_"


def _sources(env: Any) -> list[Any]:
    """Configured business sources in the order they are tried. Without any
    key, the offline mock provider keeps discovery usable in development."""
    from neocortex.scout.providers.apify import ApifyPlacesProvider
    from neocortex.scout.providers.foursquare import FoursquareProvider
    from neocortex.scout.providers.geoapify import GeoapifyProvider

    sources: list[Any] = []
    google_key = secret(env, "GOOGLE_MAPS_API_KEY")
    if google_key:
        sources.append(GooglePlacesProvider(google_key, env))
    for backup in (GeoapifyProvider(env), FoursquareProvider(env), ApifyPlacesProvider(env)):
        if backup.is_configured():
            sources.append(backup)
    return sources or [MockDiscoveryProvider()]


async def _find_businesses(
    env: Any,
    *,
    industry: str,
    geography: dict,
    max_results: int,
    skip_apify: bool = False,
    sources_used: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Ask each source in turn until `max_results` distinct businesses are
    found, keeping up to that many extras as spares. Search still asks for
    `max_results` so Google paging stays on today's rule. Raises when
    nothing was found and a source failed."""
    keep = max_results * 2
    found: list[dict[str, Any]] = []
    known: list[dict[str, Any]] = []
    answered: set[str] = set()
    failures: list[str] = []

    for source in _sources(env):
        if len(found) >= keep:
            break
        # Apify reads the same Google Maps listings, at a higher price.
        if source.name == "apify" and "google_places" in answered:
            continue
        if skip_apify and source.name == "apify":
            continue
        try:
            if sources_used is not None:
                sources_used.add(source.name)
            items = await source.search_businesses(
                industry=industry, geography=geography, max_results=max_results
            )
        except Exception as exc:  # noqa: BLE001 - the next source may still answer
            log_error("discovery_source_failed", exc, provider=source.name)
            failures.append(error_text(exc))
            if getattr(exc, "status", None) in REFUSED and source.name in FREE_TIERS:
                await void_rejected(env, source.name)
            continue
        # Duplicates within one source are left for the caller to count.
        fresh = [i for i in items if not find_duplicate_business_id(i, known)]
        answered.add(source.name)
        for item in fresh[: keep - len(found)]:
            found.append(item)
            known.append(
                {
                    "id": item.get("provider_record_id") or item.get("name") or "?",
                    "google_place_id": _google_place_id(item),
                    "domain": item.get("domain") or "",
                    "phone": item.get("phone") or "",
                    "name": item.get("name") or "",
                    "address": item.get("address") or "",
                }
            )

    # A backup may have nothing for this industry; that must not turn the main
    # source's failure into "0 businesses found".
    if failures and not found:
        raise RuntimeError("No business source could answer: " + "; ".join(failures))
    return found


def _campaign_niches(campaign: dict[str, Any] | None) -> list[str]:
    niches = (campaign or {}).get("industries")
    if isinstance(niches, list):
        names = [item for item in niches if isinstance(item, str) and item]
        if names:
            return names
    industry = (campaign or {}).get("industry") or ""
    return [industry] if industry else []


def _fallback_industry(campaign: dict[str, Any] | None) -> str:
    """One stored niche, never the joined campaign.industry text."""
    niches = _campaign_niches(campaign)
    if niches:
        return niches[0]
    return ""


def _item_industry(item: dict[str, Any], campaign: dict[str, Any] | None) -> str:
    return item.get("industry") or _fallback_industry(campaign)


def _round_robin_niches(buckets: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Take one unused business from each niche in turn. First niche wins ties."""
    merged: list[dict[str, Any]] = []
    known: list[dict[str, Any]] = []
    indexes = [0] * len(buckets)
    progressed = True
    while progressed:
        progressed = False
        for i, rows in enumerate(buckets):
            while indexes[i] < len(rows):
                item = rows[indexes[i]]
                indexes[i] += 1
                if find_duplicate_business_id(item, known):
                    continue
                merged.append(item)
                known.append(
                    _dedupe_row(item.get("provider_record_id") or item.get("name") or "?", item)
                )
                progressed = True
                break
    return merged


def _rotate_geography(geography: dict, start: int) -> dict:
    """Copy geography with cities starting at `start`. Stored geography stays put."""
    cities = geography.get("cities")
    if not isinstance(cities, list) or not cities:
        return geography
    start = start % len(cities)
    if start == 0:
        return geography
    return {**geography, "cities": cities[start:] + cities[:start]}


def _tag_niche(items: list[dict[str, Any]], niche: str) -> list[dict[str, Any]]:
    tagged: list[dict[str, Any]] = []
    for item in items:
        row = dict(item)
        row["industry"] = niche
        tagged.append(row)
    return tagged


def _take_new_unique(
    items: list[dict[str, Any]], known: list[dict[str, Any]]
) -> int:
    added = 0
    for item in items:
        if find_duplicate_business_id(item, known):
            continue
        known.append(
            _dedupe_row(item.get("provider_record_id") or item.get("name") or "?", item)
        )
        added += 1
    return added


def _extend_bucket(
    bucket: list[dict[str, Any]], items: list[dict[str, Any]]
) -> None:
    known = [
        _dedupe_row(item.get("provider_record_id") or item.get("name") or "?", item)
        for item in bucket
    ]
    for item in items:
        if find_duplicate_business_id(item, known):
            continue
        bucket.append(item)
        known.append(
            _dedupe_row(item.get("provider_record_id") or item.get("name") or "?", item)
        )


async def _find_across_niches(
    env: Any, *, niches: list[str], geography: dict, max_results: int
) -> list[dict[str, Any]]:
    """Search niches in order, carrying shortage forward, then interleave."""
    remaining = max_results
    buckets: list[list[dict[str, Any]]] = [[] for _ in niches]
    geos: list[dict] = [geography for _ in niches]
    asked_for = [0] * len(niches)
    filled = [False] * len(niches)
    known: list[dict[str, Any]] = []
    failures: list[str] = []
    failed = False
    apify_used = False
    cities = geography.get("cities") if isinstance(geography.get("cities"), list) else []
    next_city = 0

    async def _search(niche: str, geo: dict, asked: int) -> list[dict[str, Any]]:
        nonlocal apify_used, failed
        used: set[str] = set()
        try:
            items = await _find_businesses(
                env,
                industry=niche,
                geography=geo,
                max_results=asked,
                skip_apify=apify_used,
                sources_used=used,
            )
        except Exception as exc:  # noqa: BLE001 - the other niches may still answer
            if "apify" in used:
                apify_used = True
            log_error("discovery_niche_failed", exc, industry=niche)
            failed = True
            failures.append(error_text(exc))
            return []
        if "apify" in used:
            apify_used = True
        tagged = _tag_niche(items, niche)
        if not tagged:
            log_event("discovery_niche_empty", industry=niche)
        return tagged

    for i, niche in enumerate(niches):
        if remaining <= 0:
            break
        asked = math.ceil(remaining / (len(niches) - i))
        geo = geography
        if cities and asked < len(cities):
            geo = _rotate_geography(geography, next_city)
            next_city = (next_city + asked) % len(cities)
        geos[i] = geo
        asked_for[i] = asked
        tagged = await _search(niche, geo, asked)
        buckets[i] = tagged
        new_unique = _take_new_unique(tagged, known)
        filled[i] = new_unique >= asked
        remaining -= min(new_unique, asked)

    merged = _round_robin_niches(buckets)
    if len(merged) < max_results:
        for i, niche in enumerate(niches):
            if len(merged) >= max_results:
                break
            if not filled[i]:
                continue
            missing = max_results - len(merged)
            tagged = await _search(niche, geos[i], asked_for[i] + missing)
            _extend_bucket(buckets[i], tagged)
            merged = _round_robin_niches(buckets)

    if failed and not merged:
        raise RuntimeError("No business source could answer: " + "; ".join(failures))
    return merged


def _google_place_id(item: dict[str, Any]) -> str:
    """Only Google Places and the Google Maps scraper return Google's ids."""
    if item.get("provider") in ("google_places", "apify"):
        return item.get("provider_record_id") or ""
    return ""


# Fields needed later to create a spare; drop the rest so the workflow
# result stays small and JSON-safe (no None).
_CANDIDATE_KEYS = (
    "provider",
    "provider_record_id",
    "name",
    "address",
    "city",
    "state",
    "country",
    "postal_code",
    "latitude",
    "longitude",
    "phone",
    "website_url",
    "domain",
    "industry",
    "business_status",
    "google_maps_uri",
    "rating",
    "review_count",
    "photo_count",
    "raw_reference",
)
_CANDIDATE_NUMS = frozenset(
    {"latitude", "longitude", "rating", "review_count", "photo_count"}
)


def compact_candidate(item: dict[str, Any]) -> dict[str, Any]:
    parsed = DISCOVERY_CANDIDATE_ADAPTER.validate_python(item)
    out: dict[str, Any] = {}
    for key in _CANDIDATE_KEYS:
        value = getattr(parsed, key)
        out[key] = (value or 0) if key in _CANDIDATE_NUMS else (value or "")
    return out


def candidate_key(item: dict[str, Any]) -> str:
    return (
        item.get("provider_record_id")
        or normalize_domain(item.get("domain") or item.get("website_url") or "")
        or normalize_phone(item.get("phone") or "")
        or f"{item.get('name', '')}|{item.get('address', '')}"
    )


def pick_spare(spares: list[dict[str, Any]], city: str) -> dict[str, Any] | None:
    """Next spare for an unreadable site: one with a website, same city if left."""
    with_site = [row for row in spares if row.get("website_url")]
    if not with_site:
        return None
    want = (city or "").strip().lower()
    if want:
        same = [row for row in with_site if (row.get("city") or "").strip().lower() == want]
        if same:
            return same[0]
    return with_site[0]


def _dedupe_row(business_id: str, item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": business_id,
        "google_place_id": _google_place_id(item),
        "domain": item.get("domain") or "",
        "phone": item.get("phone") or "",
        "name": item.get("name") or "",
        "address": item.get("address") or "",
    }


async def _refresh_gbp_claim(
    businesses: BusinessesRepo,
    business_id: str,
    item: dict[str, Any],
    gbp_state: dict[str, bool],
) -> None:
    provider_record_id = item.get("provider_record_id") or ""
    claim_status = "unknown"
    snippet = ""

    if provider_record_id.startswith(_MOCK_PROVIDER_RECORD_PREFIX):
        claim_status = "unknown"
        snippet = "mock_skip"
    elif gbp_state.get("rate_limited"):
        heuristic = infer_claim_from_places_signals(
            review_count=item.get("review_count") or 0,
            photo_count=item.get("photo_count") or 0,
            has_website=bool(item.get("website_url")),
            rating=item.get("rating") or 0,
        )
        if heuristic:
            claim_status = heuristic.get("status", "unknown")
            snippet = heuristic.get("snippet", "")
        else:
            snippet = "skipped_rate_limit"
    else:
        try:
            await asyncio.sleep(_GBP_CLAIM_PACE_SECONDS)
            claim = await scrape_gbp_claim_status(
                provider_record_id, item.get("google_maps_uri") or ""
            )
            claim_snippet = claim.get("snippet", "") or ""
            if claim_snippet in ("http_429", "http_503"):
                gbp_state["rate_limited"] = True
                heuristic = infer_claim_from_places_signals(
                    review_count=item.get("review_count") or 0,
                    photo_count=item.get("photo_count") or 0,
                    has_website=bool(item.get("website_url")),
                    rating=item.get("rating") or 0,
                )
                if heuristic:
                    claim_status = heuristic.get("status", "unknown")
                    snippet = f"{heuristic.get('snippet', '')}|{claim_snippet}"
                else:
                    claim_status = claim.get("status", "unknown")
                    snippet = claim_snippet
            else:
                claim_status = claim.get("status", "unknown")
                snippet = claim_snippet
        except Exception:  # noqa: BLE001 - best-effort, matches TS's console.warn-and-continue
            pass

    await businesses.update_gbp_claim(
        business_id,
        claim_status=claim_status,
        snippet=snippet,
        business_status=item.get("business_status") or "",
        google_maps_uri=item.get("google_maps_uri") or "",
        rating=item.get("rating") or 0,
        review_count=item.get("review_count") or 0,
        photo_count=item.get("photo_count") or 0,
    )


async def ingest_candidate(
    env: Any,
    campaign_id: str,
    item: dict[str, Any],
    *,
    industry: str,
    existing_rows: list[dict[str, Any]] | None = None,
    gbp_state: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Create or link one candidate and attach it. A retry reuses the duplicate."""
    db = Database(env.DB)
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    leads = CampaignLeadsRepo(db)
    rows = existing_rows if existing_rows is not None else await businesses.list_existing_for_dedupe()
    state = gbp_state if gbp_state is not None else {"rate_limited": False}

    duplicate_id = find_duplicate_business_id(item, rows)
    if duplicate_id:
        await sources.upsert(
            business_id=duplicate_id,
            provider=item.get("provider") or "",
            provider_record_id=item.get("provider_record_id") or "",
            raw_reference=item.get("raw_reference") or item.get("provider_record_id") or "",
        )
        await leads.attach(campaign_id=campaign_id, business_id=duplicate_id)
        if _google_place_id(item):
            await _refresh_gbp_claim(businesses, duplicate_id, item, state)
        return {
            "business_id": duplicate_id,
            "created": False,
            "linked_existing": True,
            "website_url": item.get("website_url") or "",
        }

    business = await businesses.create(
        name=item.get("name") or "",
        domain=item.get("domain") or "",
        website_url=item.get("website_url") or "",
        industry=item.get("industry") or industry,
        country=item.get("country") or "",
        state=item.get("state") or "",
        city=item.get("city") or "",
        postal_code=item.get("postal_code") or "",
        address=item.get("address") or "",
        latitude=item.get("latitude") or 0,
        longitude=item.get("longitude") or 0,
        phone=item.get("phone") or "",
        google_place_id=_google_place_id(item),
        business_status=item.get("business_status") or "",
        google_maps_uri=item.get("google_maps_uri") or "",
        rating=item.get("rating") or 0,
        review_count=item.get("review_count") or 0,
        photo_count=item.get("photo_count") or 0,
        source=item.get("provider") or "manual",
        lifecycle_status="discovered",
    )
    rows.append(_dedupe_row(business["id"], item))
    await sources.upsert(
        business_id=business["id"],
        provider=item.get("provider") or "",
        provider_record_id=item.get("provider_record_id") or "",
        raw_reference=item.get("raw_reference") or item.get("provider_record_id") or "",
    )
    await leads.attach(campaign_id=campaign_id, business_id=business["id"])
    if _google_place_id(item):
        await _refresh_gbp_claim(businesses, business["id"], item, state)
    return {
        "business_id": business["id"],
        "created": True,
        "linked_existing": False,
        "website_url": item.get("website_url") or "",
    }


async def attach_spare_candidate(
    env: Any, campaign_id: str, item: dict[str, Any]
) -> dict[str, Any]:
    """Create, link and attach one spare. Safe if the workflow step retries."""
    campaign = await CampaignsRepo(Database(env.DB)).get(campaign_id)
    industry = _item_industry(item, campaign)
    return await ingest_candidate(env, campaign_id, item, industry=industry)


async def run_campaign_discovery(
    env: Any,
    campaign_id: str,
    job_id: str,
    max_results_override: int = 0,
    *,
    research: bool = True,
) -> dict[str, Any]:
    """Port of `DiscoveryService.runCampaignDiscovery`, end to end.

    `job_id` is accepted (matching the calling convention end-to-end) but
    intentionally unused for any `jobs`-table write — see this module's
    docstring. `max_results_override` of `0` means "use the campaign's own
    `filters.max_results`" (falls back to `40` if that's also unset, same
    as the TS's `campaign.filters.maxResults ?? 40`).

    Returns `{"discovered", "created", "linked_existing",
    "skipped_duplicates_in_batch"}`. With `research=False` the website
    research is left to the caller: `"research_targets"` are this run's N
    leads with a website, `"unfinished_targets"` are unscored leads from
    earlier runs, and `"spare_candidates"` are compact dicts used only to
    replace an unreadable site (`DiscoveryWorkflow` runs one step per business).
    """
    db = Database(env.DB)
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)

    campaign = await campaigns.get(campaign_id)
    if campaign is None:
        raise ValueError("Campaign not found")

    max_results = max_results_override or campaign["filters"].get("max_results") or 40

    niches = _campaign_niches(campaign)
    if len(niches) <= 1:
        discovered = await _find_businesses(
            env,
            industry=campaign["industry"],
            geography=campaign["geography"],
            max_results=max_results,
        )
    else:
        discovered = await _find_across_niches(
            env,
            niches=niches,
            geography=campaign["geography"],
            max_results=max_results,
        )

    existing_rows = await businesses.list_existing_for_dedupe()
    gbp_state = {"rate_limited": False}

    seen_in_batch: set[str] = set()
    created = 0
    linked_existing = 0
    skipped_duplicates_in_batch = 0
    unique: list[dict[str, Any]] = []

    for item in discovered:
        batch_key = candidate_key(item)
        if batch_key in seen_in_batch:
            skipped_duplicates_in_batch += 1
            continue
        seen_in_batch.add(batch_key)
        unique.append(item)

    # Asking for N attaches N. Leftovers stay as spare candidates until a
    # researched site turns out unreadable.
    primaries = unique[:max_results]
    spare_items = unique[max_results:]
    research_targets: list[tuple[str, str, str]] = []

    for item in primaries:
        attached = await ingest_candidate(
            env,
            campaign_id,
            item,
            industry=_item_industry(item, campaign),
            existing_rows=existing_rows,
            gbp_state=gbp_state,
        )
        if attached["created"]:
            created += 1
        if attached["linked_existing"]:
            linked_existing += 1
        research_targets.append(
            (
                attached["business_id"],
                attached["website_url"],
                item.get("city") or "",
            )
        )
        if not attached["website_url"]:
            from neocortex.scout.brief_runner import maybe_run_lead_brief

            await maybe_run_lead_brief(env, attached["business_id"])

    # Only a draft becomes active: rewriting any other status (paused, or the
    # imported `ACTIVE`) would switch autopilot's recurring paid searches on.
    if campaign["status"] == "draft":
        await campaigns.update_status(campaign_id, "active")

    # Direct in-process research call (no Queues in this repo) — best
    # effort per business, matching `enqueueResearchIfWebsite`'s
    # try/except-and-warn. Imported lazily to avoid a module-level
    # import cycle concern (research.py doesn't import discovery.py today,
    # but keeping this call site's dependency direction explicit/local
    # costs nothing and matches the "keep one discovery run self-contained"
    # framing of this function).
    result: dict[str, Any] = {
        "discovered": len(discovered),
        "created": created,
        "linked_existing": linked_existing,
        "skipped_duplicates_in_batch": skipped_duplicates_in_batch,
    }
    primary_sites = [bid for bid, url, _city in research_targets if url]
    spare_candidates = [compact_candidate(item) for item in spare_items]
    if not research:
        # Leads an earlier run left unscored are finished along with the new ones.
        unfinished = await leads.list_unscored_with_website(campaign_id)
        taken = set(primary_sites)
        result["research_targets"] = primary_sites
        result["unfinished_targets"] = [bid for bid in unfinished if bid not in taken]
        result["spare_candidates"] = spare_candidates
        result["wanted"] = max_results
        return result

    from neocortex.db.repos.business_research import BusinessResearchRepo
    from neocortex.scout.research import run_business_research

    research_repo = BusinessResearchRepo(db)
    readable = 0
    unreadable: list[tuple[str, str]] = []

    async def _research(business_id: str) -> bool:
        try:
            await run_business_research(env, business_id)
        except Exception:  # noqa: BLE001 - best-effort, matches TS's console.warn-and-continue
            return False
        row = await research_repo.get_by_business_id(business_id)
        return bool(row) and row.get("research_status") == "completed"

    city_of = {bid: city for bid, _url, city in research_targets}
    for business_id in primary_sites:
        if await _research(business_id):
            readable += 1
        else:
            unreadable.append((business_id, city_of.get(business_id) or ""))

    remaining = list(spare_candidates)
    for _blocked_id, city in unreadable:
        while readable < max_results and remaining:
            spare = pick_spare(remaining, city)
            if spare is None:
                break
            remaining.remove(spare)
            attached = await ingest_candidate(
                env,
                campaign_id,
                spare,
                industry=_item_industry(spare, campaign),
                existing_rows=existing_rows,
                gbp_state=gbp_state,
            )
            if attached["created"]:
                created += 1
            if attached["linked_existing"]:
                linked_existing += 1
            if attached["website_url"] and await _research(attached["business_id"]):
                readable += 1
                break
            # Spare also unreadable: it stays for manual review; try another.

    result["created"] = created
    result["linked_existing"] = linked_existing
    return result
