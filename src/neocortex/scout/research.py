"""Per-business website research orchestration.

Ported from `ResearchService.runResearch`/`enqueueForCampaign` in
`scout-legacy/apps/api/src/services/research.ts` — logic only, not
syntax. Deliberate deviations, per the Scout-vertical architecture
decisions already made for neocortex:

  - No `workspaceId` (single-tenant).
  - No Cloudflare Queues / no `jobs`-table writes here at all — same
    division of responsibility as `discovery.py::run_campaign_discovery`
    relative to the generic `jobs` harness (see that module's docstring).
    The TS's `jobService.markRunning/updateProgress/markCompleted/
    markFailed` calls, and the `lifecycleStatus = "RESEARCHING"` write at
    the start of `runResearch`, are intentionally NOT ported — this
    phase's spec only calls for the final `lifecycle_status = "discovered"`
    write on success, not an intermediate "researching" state (there's no
    schema/consumer need for it yet, and keeping this function to exactly
    the steps the spec enumerates keeps its surface easy to verify against
    that spec).
  - AI analysis / enrichment run inline after a successful research write
    (`_analyze_and_enrich`), best effort: failures are logged, not raised.
    Lazy imports avoid cycles.
  - `content_hash` is computed with stdlib `hashlib.sha256` (no new
    dependency) over the same `f"{path}:{html[:2000]}"`-joined-by-`"|"`
    input the TS's `sha256Hex` call hashes.

On fetch/signal-extraction failure, this function does NOT raise — it
upserts a `research_status="failed"` row (mirroring the TS catch block)
and returns `{"ok": False, "status": "failed", "error": ...}` instead,
UNLESS the business has no `website_url` at all (or doesn't exist), in
which case it raises `ValueError` (mirrors the TS's `if (!biz) throw
...`/`if (!biz.websiteUrl) throw ...` guards, which run BEFORE the
try/catch that wraps everything else). This split matters for
`DiscoveryWorkflow`/`ResearchWorkflow`: a raised `ValueError` here
propagates up through the Workflow step and marks that Workflow instance
`errored` (a structural misuse, e.g. calling research on a business that
was never given a website), whereas a website-fetch failure is a normal,
expected per-business outcome recorded in `business_research` and never
fails the Workflow itself.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from neocortex.db.models import Business, CampaignLead
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.session import Database
from neocortex.obs import error_text, log_error
from neocortex.scout.enrichment import schemas as _enrichment_schemas  # noqa: F401
from neocortex.scout.pipeline_schemas import load_signals
from neocortex.scout.deterministic_scores import compute_deterministic_scores, should_analyze_with_ai
from neocortex.scout.free_tier import REFUSED, is_configured, void_rejected
from neocortex.scout.lifecycle import ACTED, after_analysis, after_research
from neocortex.scout.website_fetcher import fetch_website, looks_like_html
from neocortex.scout.website_signals import extract_signals
from neocortex.scout.website_text import extract_page_text

# Port of `RESEARCH_TTL_MS` (7 days) in `research.ts`.
RESEARCH_TTL_SECONDS = 7 * 24 * 60 * 60
# Bump when detection changes. Version 3 stores visible page text.
DETECTOR_VERSION = 3


def _age_seconds(iso_timestamp: str) -> float | None:
    """Best-effort age (in seconds) of an ISO-8601 timestamp relative to
    now. Returns `None` on anything unparseable so callers can treat a
    corrupt/missing timestamp as "not fresh" rather than crash."""
    if not iso_timestamp:
        return None
    try:
        parsed = datetime.fromisoformat(iso_timestamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - parsed).total_seconds()


def _signals_version(existing: dict[str, Any]) -> Any:
    parsed = load_signals(existing.get("signals_json") or "{}")
    return parsed.get("detector_version")


def _is_fresh(existing: dict[str, Any] | None) -> bool:
    """Port of the TS's repeated freshness check: a `COMPLETED` row whose
    `researched_at` is younger than `RESEARCH_TTL_SECONDS`."""
    if not existing:
        return False
    if existing.get("research_status") != "completed":
        return False
    # A cache from an older detector still has the old booking/SSL flags.
    if _signals_version(existing) != DETECTOR_VERSION:
        return False
    age = _age_seconds(existing.get("researched_at") or "")
    return age is not None and age < RESEARCH_TTL_SECONDS


_FIRECRAWL_NOTE = "Firecrawl could not read it either"


def _firecrawl_failed_recently(existing: dict[str, Any] | None) -> bool:
    """Every run retries unreadable sites; paying for the same dead site each
    time would use up the monthly credits."""
    if not existing or _FIRECRAWL_NOTE not in str(existing.get("research_summary") or ""):
        return False
    age = _age_seconds(existing.get("updated_at") or "")
    return age is not None and age < RESEARCH_TTL_SECONDS


def _content_hash(pages: list[dict[str, Any]]) -> str:
    """Port of the TS's `sha256Hex(...)` over
    `fetched.pages.map(p => path + ":" + p.html.slice(0, 2000)).join("|")`,
    using stdlib `hashlib` (no new dependency)."""
    joined = "|".join(f"{p.get('path', '')}:{(p.get('html') or '')[:2000]}" for p in pages)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


async def _needs_scoring(db: Database, business_id: str) -> bool:
    """True when the lead has no score, or joined a campaign (so possibly a
    different ICP) after it was last scored."""
    score = await LeadScoresRepo(db).get_by_business_id(business_id)
    if score is None:
        return True
    with db.session() as session:
        added_at = session.scalar(
            select(func.max(CampaignLead.added_at)).where(
                CampaignLead.business_id == business_id
            )
        )
    added_at = str(added_at or "")
    return added_at > str(score.get("updated_at") or score.get("created_at") or "")


async def _retire_failed_read(
    db: Database, business: dict[str, Any], *, not_a_website: bool
) -> None:
    """A re-read that fails must not leave yesterday's ready note in place.

    Not HTML means the URL is not a real site: drop the score. A 403 or
    timeout may be temporary, so the old score stays, but the lead is no
    longer shown as ready or qualified until a later successful read.
    """
    status = (business.get("lifecycle_status") or "").lower()
    if status in ACTED:
        return
    business_id = business["id"]
    if not_a_website:
        await LeadScoresRepo(db).delete_for_business(business_id)
    dossier = await LeadDossiersRepo(db).get_by_business_id(business_id)
    if dossier and dossier.get("status") == "ready":
        await LeadDossiersRepo(db).set_status(business_id, "stale")
    businesses = BusinessesRepo(db)
    if not_a_website:
        await businesses.set_lifecycle_status(business_id, "discovered")
    elif status in ("qualified", "outreach_ready"):
        await businesses.set_lifecycle_status(
            business_id, after_analysis(status, False)
        )


async def _analyze_and_enrich(
    env: Any, business_id: str, *, analyze: bool, force: bool = False
) -> None:
    """Best-effort follow-ups: one failing must not stop the other, nor fail
    the research that already succeeded."""
    if analyze:
        try:
            from neocortex.scout.analysis import run_business_analysis

            await run_business_analysis(
                env, business_id, force=force, start_brief=False
            )
        except Exception as exc:  # noqa: BLE001
            log_error("lead_analysis_failed", exc, business_id=business_id)
    try:
        from neocortex.scout.enrichment_service import run_business_enrichment

        await run_business_enrichment(env, business_id, force=force)
    except Exception as exc:  # noqa: BLE001
        log_error("lead_enrichment_failed", exc, business_id=business_id)


async def run_business_research(env: Any, business_id: str, force: bool = False) -> dict[str, Any]:
    """Port of `ResearchService.runResearch`'s core logic (minus the
    job-status/progress calls — see this module's docstring).

    Returns one of:
      - `{"skipped": True, "reason": "fresh_cache", "research": {...}}`
      - `{"ok": True, "status": "completed", "should_analyze": bool}`
      - `{"ok": False, "status": "failed", "error": str}`
    Raises `ValueError` if the business doesn't exist or has no
    `website_url` at all.
    """
    db = Database(env.DB)
    businesses = BusinessesRepo(db)
    research_repo = BusinessResearchRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")
    if not business.get("website_url"):
        from neocortex.scout.brief_runner import maybe_run_lead_brief

        await maybe_run_lead_brief(env, business_id)
        raise ValueError("business has no website url")

    existing = await research_repo.get_by_business_id(business_id)
    if not force:
        if _is_fresh(existing):
            # A run that died after saving research left the lead unscored;
            # finish it instead of skipping it for the whole cache window.
            await _analyze_and_enrich(
                env,
                business_id,
                analyze=await _needs_scoring(db, business_id),
            )
            from neocortex.scout.brief_runner import maybe_run_lead_brief

            await maybe_run_lead_brief(env, business_id)
            return {"skipped": True, "reason": "fresh_cache", "research": existing}

    try:
        fetched = await fetch_website(business["website_url"])
        pages = fetched.get("pages") or []
        tried_firecrawl = not force and _firecrawl_failed_recently(existing)
        try:
            from neocortex.scout.firecrawl import fetch_with_firecrawl, is_js_shell, needs_browser

            if (
                not tried_firecrawl
                and is_configured(env, "firecrawl")
                and needs_browser(fetched)
            ):
                scraped = await fetch_with_firecrawl(env, business["website_url"])
                tried_firecrawl = True
                rendered = [p for p in scraped if p["html"]]
                if rendered:
                    paths = {p["path"] for p in rendered}
                    # Keep what we did read, e.g. /contact when only "/" is down.
                    pages = rendered + [
                        p
                        for p in pages
                        if p.get("html")
                        and p.get("path") not in paths
                        and not is_js_shell(p["html"])
                    ]
        except Exception as exc:  # noqa: BLE001 - optional; keep our own pages
            log_error("firecrawl_failed", exc, business_id=business_id)
            if getattr(exc, "status", None) in REFUSED:
                await void_rejected(env, "firecrawl")
        for page in pages:
            html = page.get("html") or ""
            if html.strip() and not looks_like_html(html):
                page["html"] = ""
                page["error"] = page.get("error") or "Not HTML"
        if not any((p.get("html") or "").strip() for p in pages):
            home = pages[0] if pages else {}
            detail = home.get("error") or f"HTTP {home.get('status') or 0}"
            note = f"; {_FIRECRAWL_NOTE}" if tried_firecrawl else ""
            raise RuntimeError(f"Website returned no readable page ({detail}){note}")
        signals = extract_signals(pages)
        signals["detector_version"] = DETECTOR_VERSION
        signals["page_text"] = extract_page_text(pages)
        scores = compute_deterministic_scores(signals, bool(fetched.get("ssl_enabled")))
    except Exception as exc:  # noqa: BLE001 - recorded on the research row, not raised
        error_message = error_text(exc)
        await research_repo.upsert(
            business_id, research_status="failed", research_summary=error_message
        )
        # No page means no signals to score. Automatic enrichment stays
        # website-only until a later successful read.
        await _analyze_and_enrich(env, business_id, analyze=False, force=force)
        refreshed = await businesses.get(business_id) or business
        await _retire_failed_read(
            db, refreshed, not_a_website="Not HTML" in error_message
        )
        from neocortex.scout.brief_runner import maybe_run_lead_brief

        await maybe_run_lead_brief(env, business_id)
        return {"ok": False, "status": "failed", "error": error_message}

    homepage = next((p for p in pages if p.get("path") == "/"), pages[0] if pages else None)
    website_status = (
        "ok" if homepage and 200 <= int(homepage.get("status") or 0) < 400 else "error"
    )

    summary_parts = []
    if signals.get("website_title"):
        summary_parts.append(f"Title: {signals['website_title']}")
    summary_parts.append(f"SSL: {'yes' if fetched.get('ssl_enabled') else 'no'}")
    summary_parts.append(f"Contact form: {'yes' if signals.get('has_contact_form') else 'no'}")
    summary_parts.append(f"Booking: {'yes' if signals.get('has_booking') else 'no'}")
    summary_parts.append(f"Chat: {'yes' if signals.get('has_chat') else 'no'}")
    summary_parts.append(f"Lead capture score: {scores.get('lead_capture_score')}")
    summary_parts.append(f"Conversion score: {scores.get('conversion_score')}")
    summary = " · ".join(summary_parts)

    now = datetime.now(timezone.utc).isoformat()
    pages_summary = [
        {
            "path": p.get("path", ""),
            "status": p.get("status", 0),
            "final_url": p.get("final_url", ""),
            "error": p.get("error", "") or "",
            "bytes": len(p.get("html") or ""),
            "source": p.get("source") or "direct",
        }
        for p in pages
    ]

    await research_repo.upsert(
        business_id,
        website_status=website_status,
        website_title=signals.get("website_title", "") or "",
        website_technology=", ".join(signals.get("technology") or []),
        ssl_enabled=bool(fetched.get("ssl_enabled")),
        mobile_score=scores.get("mobile_score", 0) or 0,
        seo_score=scores.get("seo_score", 0) or 0,
        conversion_score=scores.get("conversion_score", 0) or 0,
        lead_capture_score=scores.get("lead_capture_score", 0) or 0,
        technical_score=scores.get("technical_score", 0) or 0,
        has_contact_form=bool(signals.get("has_contact_form")),
        has_booking=bool(signals.get("has_booking")),
        has_chat=bool(signals.get("has_chat")),
        has_online_payment=bool(signals.get("has_online_payment")),
        has_analytics=bool(signals.get("has_analytics")),
        has_social_links=bool(signals.get("has_social_links")),
        has_phone_cta=bool(signals.get("has_phone_cta")),
        has_email_cta=bool(signals.get("has_email_cta")),
        has_google_profile=bool(signals.get("has_google_profile")),
        signals_json=json.dumps(signals),
        evidence_json=json.dumps(signals.get("evidence") or []),
        pages_json=json.dumps(pages_summary),
        research_summary=summary,
        content_hash=_content_hash(pages),
        research_status="completed",
        researched_at=now,
    )

    await businesses.set_lifecycle_status(
        business_id, after_research(business.get("lifecycle_status") or "")
    )

    # Every researched lead is scored: qualification is an ICP decision, so a
    # good website is no reason to leave the lead unscored.
    await _analyze_and_enrich(env, business_id, analyze=True, force=force)

    from neocortex.scout.brief_runner import maybe_run_lead_brief

    await maybe_run_lead_brief(env, business_id)

    return {"ok": True, "status": "completed", "should_analyze": should_analyze_with_ai(scores)}


async def run_campaign_research(env: Any, campaign_id: str) -> dict[str, Any]:
    """Port of `ResearchService.enqueueForCampaign`: best-effort
    `run_business_research` for every campaign lead whose business has a
    non-empty `website_url`.     Uses a raw joined query (same shape as the TS's raw
    `env.DB.prepare(...)` call in `enqueueForCampaign`) rather than a new
    `CampaignLeadsRepo` method, since nothing else in this codebase needs
    a `campaign_leads` JOIN `businesses` query and that repo has no reason
    to grow a business-shaped return type for this one caller.
    """
    db = Database(env.DB)
    with db.session() as session:
        fetched = session.execute(
            select(CampaignLead.business_id, Business.website_url)
            .join(Business, Business.id == CampaignLead.business_id)
            .where(
                CampaignLead.campaign_id == campaign_id,
                Business.website_url != "",
            )
        ).all()
        rows = [
            {"business_id": business_id, "website_url": website_url}
            for business_id, website_url in fetched
        ]

    candidates = len(rows)
    researched = 0
    for row in rows:
        try:
            await run_business_research(env, row["business_id"])
            researched += 1
        except Exception:  # noqa: BLE001 - best-effort, matches TS's catch-and-continue
            continue

    return {"candidates": candidates, "researched": researched}
