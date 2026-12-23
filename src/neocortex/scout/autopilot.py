"""Scout autopilot orchestration — port of lead-gen `AutopilotService`.

Source: `apps/api/src/services/autopilot.ts`. Adaptations for neocortex:
  - No `workspace_id` (single-tenant).
  - Discovery is an in-process `run_campaign_discovery` call (no Queues);
    a `jobs` row is created when possible so the run is pollable.
  - Enrichment / dossier are called by contract import paths owned by
    parallel agents; ImportError and runtime failures are swallowed per
    lead so one missing sibling never aborts the whole cron tick.
  - Lifecycle statuses and report keys are snake_case / lowercase.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from neocortex.auth.middleware import purge_expired_demo_users
from neocortex.db.d1 import D1
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.jobs import JobsRepo

_ENRICHABLE_LIFECYCLES = frozenset({"qualified", "contact_found", "analyzing"})


async def run_autopilot(env: Any) -> dict[str, Any]:
    """Run one autopilot tick. Returns an `AutopilotReport` dict (snake_case)."""
    db = D1(env.DB)
    await purge_expired_demo_users(db)
    try:
        from neocortex.scout.enrichment_service import recheck_unknown_emails

        await recheck_unknown_emails(env)
    except Exception:  # noqa: BLE001 — a retry miss must not abort the tick
        pass
    campaigns_repo = CampaignsRepo(db)
    jobs_repo = JobsRepo(db)

    campaigns = await campaigns_repo.list_autopilot_campaigns()
    report: dict[str, Any] = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "campaigns": [],
    }

    for campaign in campaigns:
        campaign_id = campaign["id"]
        lead_count_row = await db.first(
            "SELECT COUNT(*) AS c FROM campaign_leads WHERE campaign_id = ?",
            campaign_id,
        )
        lead_count = int(lead_count_row["c"]) if lead_count_row else 0
        target = int(campaign.get("autopilot_target_leads") or 40)
        discovery_enqueued = False

        if lead_count < target:
            filters = campaign.get("filters") or {}
            needed = min(
                target - lead_count,
                int(filters.get("max_results") or 40),
            )
            discovery_enqueued = await _maybe_run_discovery(
                env, jobs_repo, campaign_id, needed
            )

        enriched = 0
        dossier_count = 0
        min_score = float(campaign.get("autopilot_min_score") or 0.55)
        if min_score <= 1:  # stored as a fraction; lead scores are 0-100
            min_score *= 100
        try:
            scored = await db.all(
                """
                SELECT b.id AS business_id,
                       ls.overall_score AS score,
                       b.lifecycle_status AS lifecycle
                FROM campaign_leads cl
                INNER JOIN businesses b ON b.id = cl.business_id
                INNER JOIN lead_scores ls ON ls.business_id = b.id
                WHERE cl.campaign_id = ?
                  AND ls.overall_score >= ?
                  AND b.lifecycle_status IN ('qualified', 'contact_found', 'analyzing')
                LIMIT 20
                """,
                campaign_id,
                min_score,
            )
        except Exception:  # noqa: BLE001 — table may lag a migration; skip enrich loop
            scored = []

        for row in scored:
            lifecycle = row.get("lifecycle") or ""
            business_id = row.get("business_id") or ""
            if not business_id:
                continue

            if lifecycle in _ENRICHABLE_LIFECYCLES:
                try:
                    from neocortex.scout.enrichment_service import run_business_enrichment

                    await run_business_enrichment(env, business_id)
                    enriched += 1
                except Exception:  # noqa: BLE001 — ImportError / throttle / missing module
                    pass

            try:
                from neocortex.scout.dossier import run_generate_dossier

                result = await run_generate_dossier(env, business_id)
                if not (isinstance(result, dict) and result.get("skipped")):
                    dossier_count += 1
            except Exception:  # noqa: BLE001 — ImportError / skip / missing module
                pass

        report["campaigns"].append(
            {
                "campaign_id": campaign_id,
                "name": campaign.get("name") or "",
                "lead_count": lead_count,
                "target": target,
                "discovery_enqueued": discovery_enqueued,
                "enriched": enriched,
                "dossiers": dossier_count,
            }
        )

    return report


async def _maybe_run_discovery(
    env: Any,
    jobs_repo: JobsRepo,
    campaign_id: str,
    needed: int,
) -> bool:
    """Best-effort discovery trigger. Returns True if discovery was already
    active or the in-process call completed without raising."""
    try:
        active = await jobs_repo.find_active(
            type="discover_campaign", entity_type="campaign", entity_id=campaign_id
        )
    except Exception:  # noqa: BLE001
        active = None

    if active is not None:
        return True

    try:
        job_id = await jobs_repo.create(
            type="discover_campaign",
            entity_type="campaign",
            entity_id=campaign_id,
            payload={
                "campaign_id": campaign_id,
                "max_results": needed,
                "source": "autopilot",
            },
        )
        await jobs_repo.update_status(job_id, "running")
    except Exception:  # noqa: BLE001 — fall back to a synthetic id
        job_id = f"autopilot_{campaign_id}"

    try:
        from neocortex.scout.discovery import run_campaign_discovery

        await run_campaign_discovery(env, campaign_id, job_id, needed)
        status, error = "completed", ""
    except Exception as exc:  # noqa: BLE001 — best-effort; do not abort the tick
        status, error = "failed", str(exc)[:500]
    # Close the row, or it would block this campaign's next discovery.
    try:
        await jobs_repo.update_status(job_id, status, error=error)
    except Exception:  # noqa: BLE001
        pass
    return status == "completed"
