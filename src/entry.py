"""Worker entrypoint — FastAPI ASGI app + Workflows.

`/api/*`, `/internal/*`, `/webhooks/*`, and `/health` are served by the
FastAPI app (`neocortex.api.app`). Unmatched `/webhooks/*` paths fall
through to ASSETS exactly as before. Non-API paths are served from ASSETS.

The FastAPI app is imported at module top level so the Worker snapshot
includes it (lazy loading made cold start ~5 s).
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

from sqlalchemy.exc import SQLAlchemyError
from workers import Response, WorkerEntrypoint, WorkflowEntrypoint, asgi

from neocortex.api.app import app
from neocortex.db.session import Database
from neocortex.jobs.schemas import JobWorkflowPayload, LeadBriefWorkflowPayload
from neocortex.knowledge.schemas import parse_knowledge_index_payload
from neocortex.scout.pipeline_schemas import (
    BusinessWorkflowPayload,
    DiscoveryWorkflowPayload,
)
from neocortex.obs import error_text, log_error, log_event


def _path_of(request) -> str:
    url = request.url
    raw = url if isinstance(url, str) else getattr(url, "pathname", str(url))
    if "://" in raw:
        raw = urlparse(raw).path
    return raw


def _to_py(value):
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        return to_py()
    return value


def _safe_step(step, name: str, fn, config=None):
    """Run `fn` as a Workflow step, stripping SQL text before it crosses to JS."""

    async def run():
        try:
            return await fn()
        except SQLAlchemyError as exc:
            raise RuntimeError(error_text(exc)) from None

    if config is None:
        return step.do(name)(run)
    return step.do(name, config=config)(run)


def _event_payload_dict(event) -> dict:
    raw = _to_py(getattr(event, "payload", None))
    if isinstance(raw, dict):
        return raw
    if raw is None:
        raise TypeError("workflow payload missing")
    return dict(raw)


def _is_fastapi_path(path: str) -> bool:
    return (
        path == "/health"
        or path.startswith("/api/")
        or path.startswith("/internal/")
        or path.startswith("/webhooks/")
    )


def _response_header(response, name: str) -> str | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    getter = getattr(headers, "get", None)
    if callable(getter):
        value = getter(name)
        if value is None:
            value = getter(name.lower())
        return value
    return None


async def _serve_assets_or_404(env, request, path: str):
    if hasattr(env, "ASSETS") and env.ASSETS is not None:
        return "assets", await env.ASSETS.fetch(request)
    return "fallback_404", Response(
        json.dumps({"error": "not found", "path": path}),
        status=404,
        headers={"content-type": "application/json"},
    )


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        path = _path_of(request)
        method = (request.method or "GET").upper()
        started = time.perf_counter()
        status = 500
        handler = "dispatch"
        logged_by_app = False

        try:
            if _is_fastapi_path(path):
                handler = "fastapi"
                logged_by_app = True
                asgi_request = request
                if path.startswith("/webhooks/"):
                    clone = getattr(request, "clone", None)
                    if callable(clone):
                        asgi_request = clone()
                response = await asgi.fetch(app, asgi_request, self.env, self.ctx)
                unmatched = _response_header(response, "x-neocortex-unmatched")
                if path.startswith("/webhooks/") and unmatched == "1":
                    logged_by_app = False
                    handler, response = await _serve_assets_or_404(
                        self.env, request, path
                    )
            else:
                handler, response = await _serve_assets_or_404(
                    self.env, request, path
                )

            status = int(getattr(response, "status", 200) or 200)
            return response
        except Exception as exc:
            if not logged_by_app:
                log_error(
                    "request_failed",
                    exc,
                    method=method,
                    path=path,
                    handler=handler,
                )
            if isinstance(exc, SQLAlchemyError):
                raise RuntimeError(error_text(exc)) from None
            raise
        finally:
            # FastAPI middleware already logs API / internal / health / matched webhooks.
            # Skip noisy asset static-file chatter; keep API / internal / health.
            if not logged_by_app and (
                handler != "assets"
                or path.startswith("/api/")
                or path.startswith("/internal/")
            ):
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                log_event(
                    "request",
                    method=method,
                    path=path,
                    status=status,
                    handler=handler,
                    duration_ms=duration_ms,
                )


async def _record_job(env, step, job_id: str, status: str, error: str = "") -> None:
    """Persist a job's final status. Never raises: bookkeeping must not turn
    a finished run into a failed one."""
    if not job_id:
        return
    try:

        async def record():
            from neocortex.db.repos.jobs import JobsRepo

            await JobsRepo(Database(env.DB)).update_status(job_id, status, error=error)
            return {"ok": True}

        await _safe_step(step, "record-job-status", record)()
    except Exception as exc:
        log_error("job_status_write_failed", exc, job_id=job_id, status=status)


async def _run_job(env, event, step, name: str, work):
    """Run `work` as one durable step and record the job's outcome."""
    payload = JobWorkflowPayload.model_validate(_event_payload_dict(event))
    job_id = payload.job_id or ""

    async def run_step():
        return await work()

    try:
        result = await _safe_step(step, name, run_step)()
    except Exception as exc:
        await _record_job(env, step, job_id, "failed", error_text(exc)[:500])
        raise
    await _record_job(env, step, job_id, "completed")
    return result


class SpikeWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        async def ping():
            return {"ok": True, "step": "ping"}

        result = await _safe_step(step, "ping", ping)()
        await step.sleep("brief-pause", "2 seconds")

        async def pong():
            return {"ok": True, "step": "pong", "prior": result}

        return await _safe_step(step, "pong", pong)()


class AutopilotWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        async def run_ap():
            from neocortex.scout.autopilot import run_autopilot

            return await run_autopilot(self.env)

        return await _safe_step(step, "run-autopilot", run_ap)()


class KnowledgeIndexWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = parse_knowledge_index_payload(_event_payload_dict(event))
        document_id = payload.document_id

        async def work():
            from neocortex.knowledge.ingestion import process_document

            await process_document(self.env, document_id)
            return {"ok": True, "document_id": document_id}

        return await _run_job(self.env, event, step, "process-document", work)


class DiscoveryWorkflow(WorkflowEntrypoint):
    """The whole lead pipeline: find businesses in one step, then research,
    score and enrich each in its own step (so a long campaign neither hits the
    step timeout nor repeats the paid search), then write the outreach notes
    for every lead that qualified."""

    async def run(self, event, step):
        payload = DiscoveryWorkflowPayload.model_validate(_event_payload_dict(event))
        campaign_id = payload.campaign_id
        job_id = payload.job_id or ""
        max_results = payload.max_results

        async def run_discovery():
            from neocortex.scout.discovery import run_campaign_discovery

            return await run_campaign_discovery(
                self.env, campaign_id, job_id, max_results, research=False
            )

        try:
            result = await _safe_step(step, "run-discovery", run_discovery)()
        except Exception as exc:
            await _record_job(self.env, step, job_id, "failed", error_text(exc)[:500])
            raise

        research_failed = 0
        dossiers = 0
        readable = 0
        created = int(result.get("created") or 0)
        linked_existing = int(result.get("linked_existing") or 0)
        wanted = int(result.get("wanted") or 0)

        async def _after_lead(lead: dict) -> None:
            nonlocal dossiers
            if lead.get("qualified"):
                try:
                    await self._dossier_step(step, lead["business_id"], campaign_id)()
                    dossiers += 1
                except Exception as exc:
                    log_error("lead_dossier_failed", exc, business_id=lead["business_id"])

        async def _research_one(business_id: str, *, count_readable: bool) -> dict:
            nonlocal research_failed, readable
            try:
                lead = await self._research_step(step, business_id)()
            except Exception as exc:
                research_failed += 1
                log_error("lead_research_failed", exc, business_id=business_id)
                return {"business_id": business_id, "readable": False, "qualified": False, "city": ""}
            if count_readable and lead.get("readable"):
                readable += 1
            await _after_lead(lead)
            return lead

        unreadable: list[dict] = []
        for business_id in result.get("research_targets") or []:
            lead = await _research_one(business_id, count_readable=True)
            if not lead.get("readable"):
                unreadable.append(lead)
        # Earlier unscored leads are finished, but they do not count toward N.
        for business_id in result.get("unfinished_targets") or []:
            await _research_one(business_id, count_readable=False)

        from neocortex.scout.discovery import pick_spare

        remaining = list(result.get("spare_candidates") or [])
        for blocked in unreadable:
            while wanted and readable < wanted and remaining:
                spare = pick_spare(remaining, blocked.get("city") or "")
                if spare is None:
                    break
                remaining.remove(spare)
                try:
                    lead = await self._spare_step(step, campaign_id, spare)()
                except Exception as exc:
                    research_failed += 1
                    log_error("lead_spare_failed", exc, campaign_id=campaign_id)
                    continue
                if lead.get("created"):
                    created += 1
                if lead.get("linked_existing"):
                    linked_existing += 1
                if lead.get("readable"):
                    readable += 1
                    await _after_lead(lead)
                    break
                # Spare also unreadable: it stays for review; try another.

        await _record_job(self.env, step, job_id, "completed")
        return {
            **result,
            "created": created,
            "linked_existing": linked_existing,
            "research_failed": research_failed,
            "dossiers": dossiers,
        }

    def _research_step(self, step, business_id):
        async def research():
            from neocortex.db.repos.business_research import BusinessResearchRepo
            from neocortex.db.repos.businesses import BusinessesRepo
            from neocortex.scout.research import run_business_research

            await run_business_research(self.env, business_id)
            db = Database(self.env.DB)
            business = await BusinessesRepo(db).get(business_id) or {}
            row = await BusinessResearchRepo(db).get_by_business_id(business_id) or {}
            status = business.get("lifecycle_status") or ""
            return {
                "business_id": business_id,
                "qualified": status in ("qualified", "outreach_ready"),
                "readable": row.get("research_status") == "completed",
                "city": business.get("city") or "",
            }

        return _safe_step(
            step,
            f"research-{business_id}",
            research,
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )

    def _spare_step(self, step, campaign_id, candidate):
        from neocortex.scout.discovery import candidate_key

        key = "".join(
            ch if ch.isalnum() or ch in "-_" else "_"
            for ch in (candidate_key(candidate) or "spare")
        )[:80]

        async def use_spare():
            from neocortex.db.repos.business_research import BusinessResearchRepo
            from neocortex.db.repos.businesses import BusinessesRepo
            from neocortex.scout.discovery import attach_spare_candidate
            from neocortex.scout.research import run_business_research

            attached = await attach_spare_candidate(self.env, campaign_id, candidate)
            business_id = attached["business_id"]
            if attached.get("website_url"):
                await run_business_research(self.env, business_id)
            db = Database(self.env.DB)
            business = await BusinessesRepo(db).get(business_id) or {}
            row = await BusinessResearchRepo(db).get_by_business_id(business_id) or {}
            status = business.get("lifecycle_status") or ""
            return {
                "business_id": business_id,
                "qualified": status in ("qualified", "outreach_ready"),
                "readable": row.get("research_status") == "completed",
                "city": business.get("city") or "",
                "created": bool(attached.get("created")),
                "linked_existing": bool(attached.get("linked_existing")),
            }

        return _safe_step(
            step,
            f"spare-{key}",
            use_spare,
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )

    def _dossier_step(self, step, business_id, campaign_id):
        async def dossier():
            from neocortex.scout.dossier import run_generate_dossier

            await run_generate_dossier(self.env, business_id, campaign_id)
            return {"business_id": business_id}

        return _safe_step(
            step,
            f"dossier-{business_id}",
            dossier,
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )


class ResearchWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = BusinessWorkflowPayload.model_validate(_event_payload_dict(event))
        business_id = payload.business_id
        force = payload.force

        async def work():
            from neocortex.scout.research import run_business_research

            return await run_business_research(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-research", work)


class AnalyzeWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = BusinessWorkflowPayload.model_validate(_event_payload_dict(event))
        business_id = payload.business_id
        force = payload.force

        async def work():
            from neocortex.scout.analysis import run_business_analysis

            return await run_business_analysis(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-analyze", work)


class EnrichWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = BusinessWorkflowPayload.model_validate(_event_payload_dict(event))
        business_id = payload.business_id
        force = payload.force

        async def work():
            from neocortex.scout.enrichment_service import run_business_enrichment

            return await run_business_enrichment(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-enrich", work)


class LeadBriefWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = LeadBriefWorkflowPayload.model_validate(_event_payload_dict(event))
        business_id = payload.business_id
        force = bool(payload.force)
        mode = str(payload.mode or "brief")
        angle_id = str(payload.angle_id or "")

        async def work():
            from neocortex.scout.brief_runner import run_lead_brief

            return await run_lead_brief(
                self.env,
                business_id,
                force=force,
                mode=mode,
                angle_id=angle_id,
            )

        return await _run_job(self.env, event, step, "run-lead-brief", work)


class DossierWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        payload = BusinessWorkflowPayload.model_validate(_event_payload_dict(event))
        business_id = payload.business_id
        force = payload.force
        campaign_id = payload.campaign_id

        async def work():
            from neocortex.scout.dossier import run_generate_dossier

            return await run_generate_dossier(
                self.env, business_id, campaign_id=campaign_id, force=force
            )

        return await _run_job(self.env, event, step, "run-dossier", work)
