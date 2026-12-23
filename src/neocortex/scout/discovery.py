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
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.business_sources import BusinessSourcesRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.obs import log_error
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
    env: Any, *, industry: str, geography: dict, max_results: int
) -> list[dict[str, Any]]:
    """Ask each source in turn until `max_results` distinct businesses are
    found. Raises when nothing was found and a source failed."""
    found: list[dict[str, Any]] = []
    known: list[dict[str, Any]] = []
    answered: set[str] = set()
    failures: list[str] = []

    for source in _sources(env):
        if len(found) >= max_results:
            break
        # Apify reads the same Google Maps listings, at a higher price.
        if source.name == "apify" and "google_places" in answered:
            continue
        try:
            items = await source.search_businesses(
                industry=industry, geography=geography, max_results=max_results
            )
        except Exception as exc:  # noqa: BLE001 - the next source may still answer
            log_error("discovery_source_failed", exc, provider=source.name)
            failures.append(str(exc))
            if getattr(exc, "status", None) in REFUSED and source.name in FREE_TIERS:
                await void_rejected(env, source.name)
            continue
        # Duplicates within one source are left for the caller to count.
        fresh = [i for i in items if not find_duplicate_business_id(i, known)]
        answered.add(source.name)
        for item in fresh[: max_results - len(found)]:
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


def _google_place_id(item: dict[str, Any]) -> str:
    """Only Google Places and the Google Maps scraper return Google's ids."""
    if item.get("provider") in ("google_places", "apify"):
        return item.get("provider_record_id") or ""
    return ""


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
    research is left to the caller and the ids to research (including unscored
    leads from earlier runs) are added as `"research_targets"` (`DiscoveryWorkflow` runs one step per business).
    """
    db = D1(env.DB)
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    leads = CampaignLeadsRepo(db)

    campaign = await campaigns.get(campaign_id)
    if campaign is None:
        raise ValueError("Campaign not found")

    max_results = max_results_override or campaign["filters"].get("max_results") or 40

    discovered = await _find_businesses(
        env,
        industry=campaign["industry"],
        geography=campaign["geography"],
        max_results=max_results,
    )

    existing_rows = await businesses.list_existing_for_dedupe()

    # Per-run GBP rate-limit flag — mirrors `DiscoveryService.gbpRateLimited`,
    # an instance field that lives for exactly one `runCampaignDiscovery`
    # call (a new `DiscoveryService` is constructed per request/run in the
    # TS too). Threaded via `nonlocal` into the closure below instead.
    gbp_rate_limited = False

    async def _refresh_gbp_claim(business_id: str, item: dict[str, Any]) -> None:
        nonlocal gbp_rate_limited
        provider_record_id = item.get("provider_record_id") or ""
        claim_status = "unknown"
        snippet = ""

        if provider_record_id.startswith(_MOCK_PROVIDER_RECORD_PREFIX):
            claim_status = "unknown"
            snippet = "mock_skip"
        elif gbp_rate_limited:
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
                    gbp_rate_limited = True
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

    seen_in_batch: set[str] = set()
    created = 0
    linked_existing = 0
    skipped_duplicates_in_batch = 0
    # (business_id, website_url) pairs to best-effort research afterwards.
    research_targets: list[tuple[str, str]] = []

    for item in discovered:
        batch_key = (
            item.get("provider_record_id")
            or normalize_domain(item.get("domain") or item.get("website_url") or "")
            or normalize_phone(item.get("phone") or "")
            or f"{item.get('name', '')}|{item.get('address', '')}"
        )
        if batch_key in seen_in_batch:
            skipped_duplicates_in_batch += 1
            continue
        seen_in_batch.add(batch_key)

        duplicate_id = find_duplicate_business_id(item, existing_rows)
        if duplicate_id:
            await sources.upsert(
                business_id=duplicate_id,
                provider=item.get("provider") or "",
                provider_record_id=item.get("provider_record_id") or "",
                raw_reference=item.get("raw_reference") or item.get("provider_record_id") or "",
            )
            await leads.attach(campaign_id=campaign_id, business_id=duplicate_id)
            if _google_place_id(item):
                await _refresh_gbp_claim(duplicate_id, item)
            linked_existing += 1
            research_targets.append((duplicate_id, item.get("website_url") or ""))
            continue

        business = await businesses.create(
            name=item.get("name") or "",
            domain=item.get("domain") or "",
            website_url=item.get("website_url") or "",
            industry=item.get("industry") or campaign["industry"],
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
        existing_rows.append(
            {
                "id": business["id"],
                "google_place_id": _google_place_id(item),
                "domain": item.get("domain") or "",
                "phone": item.get("phone") or "",
                "name": item.get("name") or "",
                "address": item.get("address") or "",
            }
        )
        await sources.upsert(
            business_id=business["id"],
            provider=item.get("provider") or "",
            provider_record_id=item.get("provider_record_id") or "",
            raw_reference=item.get("raw_reference") or item.get("provider_record_id") or "",
        )
        await leads.attach(campaign_id=campaign_id, business_id=business["id"])
        if _google_place_id(item):
            await _refresh_gbp_claim(business["id"], item)
        created += 1
        research_targets.append((business["id"], item.get("website_url") or ""))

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
    if not research:
        # Leads an earlier run left unscored are finished along with the new ones.
        unfinished = await leads.list_unscored_with_website(campaign_id)
        result["research_targets"] = list(
            dict.fromkeys([bid for bid, url in research_targets if url] + unfinished)
        )
        return result

    from neocortex.scout.research import run_business_research

    for business_id, website_url in research_targets:
        if not website_url:
            continue
        try:
            await run_business_research(env, business_id)
        except Exception:  # noqa: BLE001 - best-effort, matches TS's console.warn-and-continue
            pass

    return result
