"""Per-business contact enrichment orchestration.

Ported from `EnrichmentService.runEnrich` / `enqueueEnrich` TTL gate /
`enqueueEnrichIfDomain` in
`scout-legacy/apps/api/src/services/enrichment.ts`.

Imports `create_enrichment_router` from `neocortex.scout.enrichment.router`
by contract (sibling module). Person fields are snake_case / never-None
per `neocortex.scout.enrichment.types`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.scout.normalize import is_shared_host, normalize_domain
from neocortex.scout.lifecycle import QUALIFY_THRESHOLD, after_enrichment

# Port of `ENRICH_TTL_MS` (7 days).
ENRICH_TTL_SECONDS = 7 * 24 * 60 * 60
DEFAULT_TITLES = ["Owner", "Founder", "CEO"]
WEBSITE_ONLY_NOTE = "lead not qualified, so only its website was read"


def _age_seconds(iso_timestamp: str) -> float | None:
    if not iso_timestamp:
        return None
    try:
        parsed = datetime.fromisoformat(iso_timestamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - parsed).total_seconds()


def _is_fresh(existing: dict[str, Any] | None) -> bool:
    if not existing:
        return False
    if existing.get("enrich_status") != "completed":
        return False
    age = _age_seconds(existing.get("enriched_at") or "")
    return age is not None and age < ENRICH_TTL_SECONDS


async def _resolve_titles(db: D1, business_id: str) -> list[str]:
    lead = await db.first(
        """
        SELECT campaign_id FROM campaign_leads
        WHERE business_id = ? ORDER BY added_at DESC LIMIT 1
        """,
        business_id,
    )
    if not lead:
        return list(DEFAULT_TITLES)

    campaign = await CampaignsRepo(db).get(str(lead.get("campaign_id") or ""))
    if not campaign:
        return list(DEFAULT_TITLES)
    filters = campaign.get("filters") or {}
    titles = filters.get("target_decision_makers")
    if isinstance(titles, list) and titles:
        return [str(t) for t in titles]
    return list(DEFAULT_TITLES)


async def run_business_enrichment(
    env: Any, business_id: str, force: bool = False
) -> dict[str, Any]:
    """Port of `EnrichmentService.runEnrich` (+ TTL skip from enqueueEnrich)."""
    # Lazy import: enrichment.router may land after this module; also avoids
    # import cycles with research.py's best-effort call.
    from neocortex.scout.enrichment.router import create_enrichment_router
    from neocortex.scout.enrichment.types import normalize_email

    db = D1(env.DB)
    businesses = BusinessesRepo(db)
    enrichment_repo = BusinessEnrichmentRepo(db)
    contacts_repo = ContactsRepo(db)
    research_repo = BusinessResearchRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")
    if not business.get("domain") and not business.get("website_url"):
        raise ValueError("Business has no domain/website for enrichment")

    # Finder allowances are small, so automatic runs keep them for leads worth
    # contacting. An unscored lead still gets the full lookup.
    score = await LeadScoresRepo(db).get_by_business_id(business_id)
    rejected = score is not None and float(score.get("overall_score") or 0) < QUALIFY_THRESHOLD
    website_only = rejected and not force

    if not force:
        existing = await enrichment_repo.get_by_business_id(business_id)
        now_qualified = not rejected and WEBSITE_ONLY_NOTE in str(
            (existing or {}).get("summary") or ""
        )
        if _is_fresh(existing) and not now_qualified:
            return {
                "skipped": True,
                "reason": "fresh_cache",
                "enrichment": existing,
                "contacts": await contacts_repo.list_for_business(business_id),
            }

    ts = datetime.now(timezone.utc).isoformat()
    previous_lifecycle = business.get("lifecycle_status") or "discovered"
    await businesses.set_lifecycle_status(business_id, "enriching")
    await enrichment_repo.upsert(
        business_id, enrich_status="running", updated_at=ts
    )

    try:
        research = await research_repo.get_by_business_id(business_id)
        evidence: list[str] = []
        contact_hits: list[dict[str, Any]] = []
        if research and research.get("signals_json"):
            try:
                signals = json.loads(research["signals_json"])
                hits = signals.get("contact_hits") if isinstance(signals, dict) else None
                if isinstance(hits, list):
                    contact_hits = [h for h in hits if isinstance(h, dict)]
            except (TypeError, ValueError):
                contact_hits = []
        if research and research.get("evidence_json"):
            try:
                parsed = json.loads(research["evidence_json"])
                if isinstance(parsed, list):
                    evidence = [str(e) for e in parsed]
            except (TypeError, ValueError):
                evidence = []

        titles = await _resolve_titles(db, business_id)
        domain = normalize_domain(
            business.get("domain") or business.get("website_url") or ""
        )
        # Looking up "Jane Doe at facebook.com" would find a stranger.
        if is_shared_host(domain):
            domain = ""
        location = ", ".join(
            p
            for p in [
                business.get("city") or "",
                business.get("state") or "",
                business.get("country") or "",
            ]
            if p
        )

        router = create_enrichment_router(env)
        people = await router.enrich_business(
            business_id,
            {
                "domain": domain,
                "company_name": business.get("name") or "",
                "titles": titles,
                "location": location,
                "evidence": evidence,
                "contact_hits": contact_hits,
                "business_phone": business.get("phone") or "",
                "website_only": website_only,
            },
        )

        # Merge into existing contacts (never wipe): hand-edited rows are left
        # alone and people this run did not return are flagged stale.
        seen_ids: list[str] = []
        first_with_email = ""
        for person in people or []:
            email = normalize_email(person.get("email") or "")
            phone = str(person.get("phone") or "")
            linkedin_url = str(person.get("linkedin_url") or "")
            if not email and not phone and not linkedin_url:
                continue

            email_status = str(person.get("email_status") or "unknown").lower()
            fields = {
                "full_name": str(person.get("full_name") or ""),
                "first_name": str(person.get("first_name") or ""),
                "last_name": str(person.get("last_name") or ""),
                "title": str(person.get("title") or ""),
                "email": email,
                "email_status": email_status or "unknown",
                "phone": phone,
                "linkedin_url": linkedin_url,
                "source_provider": str(person.get("source_provider") or ""),
                "confidence": float(person.get("confidence") or 0),
                "verified_at": (
                    ts if email_status and email_status != "unknown" else ""
                ),
                "enriched_at": ts,
            }
            existing_row = await contacts_repo.find_match(
                business_id,
                email=email,
                linkedin_url=fields["linkedin_url"],
                phone=phone,
                full_name=fields["full_name"],
                title=fields["title"],
            )
            if existing_row:
                row = await contacts_repo.merge_enriched(existing_row, **fields)
            else:
                row = await contacts_repo.insert(business_id, **fields)
            if row["id"] in seen_ids:
                continue
            seen_ids.append(row["id"])
            if email and not first_with_email:
                first_with_email = row["id"]

        # A provider that errored or was skipped says nothing about the
        # contacts it found earlier, so only successful ones can retire theirs.
        await contacts_repo.mark_stale_except(
            business_id, seen_ids, sources=sorted(router.succeeded)
        )
        current = await contacts_repo.list_for_business(business_id)
        manual_primary = next(
            (c for c in current if c.get("manual_override") and c.get("is_primary")),
            None,
        )
        if first_with_email and not manual_primary:
            await contacts_repo.set_primary(business_id, first_with_email)

        saved = [
            c
            for c in await contacts_repo.list_for_business(business_id)
            if not c.get("stale")
        ]
        verified = sum(1 for c in saved if c.get("email_status") == "valid")
        summary = (
            f"{len(saved)} contacts · {verified} verified"
            if saved
            else "No contacts found from available providers"
        )
        if website_only:
            summary += f" · {WEBSITE_ONLY_NOTE}"
        reachable = any(c.get("email") or c.get("phone") for c in saved)
        content_hash = hashlib.sha256(
            json.dumps(
                {
                    "domain": business.get("domain") or "",
                    "count": len(saved),
                    "emails": [c.get("email") for c in saved if c.get("email")],
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        enrichment = await enrichment_repo.upsert(
            business_id,
            enrich_status="completed",
            contacts_found=len(saved),
            summary=summary,
            content_hash=content_hash,
            enriched_at=ts,
            updated_at=ts,
        )

        await businesses.set_lifecycle_status(
            business_id, after_enrichment(previous_lifecycle, reachable)
        )

        return {
            "ok": True,
            "skipped": False,
            "enrichment": enrichment,
            "contacts": saved,
            "summary": summary,
        }
    except Exception as exc:
        message = str(exc) or "Enrichment failed"
        await enrichment_repo.upsert(
            business_id,
            enrich_status="failed",
            summary=message,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        await businesses.set_lifecycle_status(business_id, previous_lifecycle)
        raise


async def enqueue_enrich_if_domain(
    env: Any,
    business_id: str,
    domain: str | None = None,
    website_url: str | None = None,
) -> None:
    """Best-effort enrichment kickoff (swallows errors). Port of
    `enqueueEnrichIfDomain` — runs inline instead of queueing."""
    if not domain and not website_url:
        return
    try:
        await run_business_enrichment(env, business_id, force=False)
    except Exception as exc:  # noqa: BLE001
        print(
            f"Failed to run enrichment business_id={business_id} error={exc}"
        )
