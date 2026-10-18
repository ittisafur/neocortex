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
  - AI analysis / enrichment: after a successful research write, if
    `should_analyze_with_ai(scores)` is true, best-effort
    `run_business_analysis` is invoked inline (errors swallowed —
    matches TS `enqueueAnalyze` fire-and-forget). If the business has a
    domain/website, best-effort `run_business_enrichment` likewise
    (matches `enqueueEnrichIfDomain`). Lazy imports avoid cycles.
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

from neocortex.db.d1 import D1
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.scout.deterministic_scores import compute_deterministic_scores, should_analyze_with_ai
from neocortex.scout.website_fetcher import fetch_website
from neocortex.scout.website_signals import extract_signals

# Port of `RESEARCH_TTL_MS` (7 days) in `research.ts`.
RESEARCH_TTL_SECONDS = 7 * 24 * 60 * 60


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


def _is_fresh(existing: dict[str, Any] | None) -> bool:
    """Port of the TS's repeated freshness check: a `COMPLETED` row whose
    `researched_at` is younger than `RESEARCH_TTL_SECONDS`."""
    if not existing:
        return False
    if existing.get("research_status") != "completed":
        return False
    age = _age_seconds(existing.get("researched_at") or "")
    return age is not None and age < RESEARCH_TTL_SECONDS


def _content_hash(pages: list[dict[str, Any]]) -> str:
    """Port of the TS's `sha256Hex(...)` over
    `fetched.pages.map(p => path + ":" + p.html.slice(0, 2000)).join("|")`,
    using stdlib `hashlib` (no new dependency)."""
    joined = "|".join(f"{p.get('path', '')}:{(p.get('html') or '')[:2000]}" for p in pages)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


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
    db = D1(env.DB)
    businesses = BusinessesRepo(db)
    research_repo = BusinessResearchRepo(db)

    business = await businesses.get(business_id)
    if business is None:
        raise ValueError("Business not found")
    if not business.get("website_url"):
        raise ValueError("business has no website url")

    if not force:
        existing = await research_repo.get_by_business_id(business_id)
        if _is_fresh(existing):
            return {"skipped": True, "reason": "fresh_cache", "research": existing}

    try:
        fetched = await fetch_website(business["website_url"])
        pages = fetched.get("pages") or []
        signals = extract_signals(pages)
        scores = compute_deterministic_scores(signals, bool(fetched.get("ssl_enabled")))
    except Exception as exc:  # noqa: BLE001 - recorded on the research row, not raised
        error_message = str(exc)
        await research_repo.upsert(
            business_id, research_status="failed", research_summary=error_message
        )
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

    await businesses.set_lifecycle_status(business_id, "discovered")

    should_analyze = should_analyze_with_ai(scores)

    if should_analyze:
        try:
            from neocortex.scout.analysis import run_business_analysis

            await run_business_analysis(env, business_id, force=False)
        except Exception:  # noqa: BLE001 - best-effort, matches TS enqueueAnalyze warn
            pass

    if business.get("domain") or business.get("website_url"):
        try:
            from neocortex.scout.enrichment_service import run_business_enrichment

            await run_business_enrichment(env, business_id, force=False)
        except Exception:  # noqa: BLE001 - best-effort, matches enqueueEnrichIfDomain
            pass

    return {"ok": True, "status": "completed", "should_analyze": should_analyze}


async def run_campaign_research(env: Any, campaign_id: str) -> dict[str, Any]:
    """Port of `ResearchService.enqueueForCampaign`: best-effort
    `run_business_research` for every campaign lead whose business has a
    non-empty `website_url`.     Uses a raw joined query (same shape as the TS's raw
    `env.DB.prepare(...)` call in `enqueueForCampaign`) rather than a new
    `CampaignLeadsRepo` method, since nothing else in this codebase needs
    a `campaign_leads` JOIN `businesses` query and that repo has no reason
    to grow a business-shaped return type for this one caller.
    """
    db = D1(env.DB)
    rows = await db.all(
        """
        SELECT cl.business_id AS business_id, b.website_url AS website_url
        FROM campaign_leads cl
        JOIN businesses b ON b.id = cl.business_id
        WHERE cl.campaign_id = ? AND b.website_url != ''
        """,
        campaign_id,
    )

    candidates = len(rows)
    researched = 0
    for row in rows:
        try:
            await run_business_research(env, row["business_id"])
            researched += 1
        except Exception:  # noqa: BLE001 - best-effort, matches TS's catch-and-continue
            continue

    return {"candidates": candidates, "researched": researched}
