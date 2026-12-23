"""Worker entrypoint — bare WorkerEntrypoint + domain-module dispatch.

FastAPI and Starlette were both tried for the HTTP surface and both blew the
Python Worker's 1-second cold-start CPU budget once their dependency trees
(Pydantic, OpenTelemetry) were vendored and measured against a real deploy
(1144ms and 1623ms respectively; see .notes/knowledge-base/architecture.md).
So the HTTP surface is a bare `workers.WorkerEntrypoint` with a small
hand-rolled dispatch convention instead of ASGI:

    async def handle(request, env, path: str, method: str) -> Response | None

Each domain module (neocortex.auth.routes, neocortex.llm.routes, ...) is tried
in order; the first one to return non-None wins. Anything left unhandled
falls through to the ASSETS binding (the SPA) or a JSON 404.

LAZY IMPORTS, ON PURPOSE: route modules are imported inside `fetch()`, not
at module top level. Cloudflare snapshots Worker memory right after the
top-level code finishes executing, and validates that top-level execution
against a 1-second CPU budget. Measured on this account: a bare entrypoint
with zero domain modules = 516ms; adding just two modules (auth + llm) as
EAGER top-level imports pushed it to 865-904ms with no new third-party
dependencies at all — pure code-volume cost, not package weight. At that
growth rate, importing Atlas + Scout + Voice's route modules eagerly would
blow the 1s ceiling outright with correct, lightweight, stdlib-only code.
Lazy-importing shifts that parse/exec cost from the hard startup-validation
limit to the first real request's CPU budget (configurable up to 5 minutes,
`limits.cpu_ms` in wrangler.jsonc) — slightly slower on true cold start,
never a hard failure. Do not revert this to eager imports without
re-measuring `pywrangler deploy` startup time first.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

from workers import Response, WorkerEntrypoint, WorkflowEntrypoint

from neocortex.obs import log_error, log_event


def _route_modules():
    """Imported lazily (see module docstring) — add new domain modules'
    `handle` functions here as later phases land."""
    from neocortex.auth.routes import handle as handle_auth
    from neocortex.llm.routes import handle as handle_llm
    from neocortex.jobs.routes import handle as handle_jobs
    from neocortex.knowledge.routes import handle as handle_knowledge
    from neocortex.knowledge.search_routes import handle as handle_knowledge_search
    # ICP import before handle_scout so POST /api/campaigns/from-icp
    # is claimed before the generic /api/campaigns/* matcher.
    from neocortex.scout.icp_routes import handle as handle_icp_import
    from neocortex.scout.insights_routes import handle as handle_insights
    from neocortex.scout.routes import handle as handle_scout
    from neocortex.voice.internal_routes import handle as handle_voice_internal
    from neocortex.voice.webhook_routes import handle as handle_voice_webhooks
    from neocortex.voice.routes import handle as handle_voice

    return (
        handle_auth,
        handle_llm,
        handle_jobs,
        handle_knowledge,
        handle_knowledge_search,
        handle_icp_import,
        handle_insights,
        handle_scout,
        handle_voice_internal,
        handle_voice_webhooks,
        handle_voice,
    )


def _path_of(request) -> str:
    url = request.url
    raw = url if isinstance(url, str) else getattr(url, "pathname", str(url))
    if "://" in raw:
        raw = urlparse(raw).path
    return raw


async def _handle_health(env) -> Response:
    body = {
        "ok": True,
        "service": "neocortex",
        "version": "0.1.0",
        "environment": getattr(env, "ENVIRONMENT", "unknown"),
        "framework": "workers-entrypoint",
        "routes": {
            "dispatch": "handle(request, env, path, method) -> Response | None",
            "modules": [m.__module__ for m in _route_modules()],
        },
    }
    return Response(json.dumps(body), headers={"content-type": "application/json"})


async def _handle_spike_workflow(env) -> Response:
    if not hasattr(env, "SPIKE_WORKFLOW"):
        return Response(
            json.dumps({"ok": False, "error": "SPIKE_WORKFLOW binding missing"}),
            status=503,
            headers={"content-type": "application/json"},
        )
    instance = await env.SPIKE_WORKFLOW.create()
    instance_id = getattr(instance, "id", None)
    return Response(
        json.dumps({"ok": True, "instance_id": str(instance_id or instance)}),
        headers={"content-type": "application/json"},
    )


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        path = _path_of(request)
        method = (request.method or "GET").upper()
        started = time.perf_counter()
        status = 500
        handler = "dispatch"

        try:
            if path in ("/health", "/api/health") and method == "GET":
                handler = "health"
                response = await _handle_health(self.env)
            elif path == "/api/spike/workflow" and method == "POST":
                handler = "spike_workflow"
                from neocortex.auth.middleware import require_operator_auth

                denied = await require_operator_auth(request, self.env)
                if denied is not None:
                    response = denied
                else:
                    response = await _handle_spike_workflow(self.env)
            else:
                response = None
                for module_handle in _route_modules():
                    response = await module_handle(request, self.env, path, method)
                    if response is not None:
                        handler = getattr(module_handle, "__module__", "route")
                        break

                if response is None:
                    if path.startswith("/api/") or path.startswith("/internal/"):
                        handler = "api_404"
                        response = Response(
                            json.dumps({"error": "not found", "path": path}),
                            status=404,
                            headers={"content-type": "application/json"},
                        )
                    elif hasattr(self.env, "ASSETS") and self.env.ASSETS is not None:
                        handler = "assets"
                        response = await self.env.ASSETS.fetch(request)
                    else:
                        handler = "fallback_404"
                        response = Response(
                            json.dumps({"error": "not found", "path": path}),
                            status=404,
                            headers={"content-type": "application/json"},
                        )

            status = int(getattr(response, "status", 200) or 200)
            return response
        except Exception as exc:
            log_error(
                "request_failed",
                exc,
                method=method,
                path=path,
                handler=handler,
            )
            raise
        finally:
            # Skip noisy asset static-file chatter; keep API / internal / health.
            if handler != "assets" or path.startswith("/api/") or path.startswith(
                "/internal/"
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

        @step.do("record-job-status")
        async def record():
            from neocortex.db.d1 import D1
            from neocortex.db.repos.jobs import JobsRepo

            await JobsRepo(D1(env.DB)).update_status(job_id, status, error=error)
            return {"ok": True}

        await record()
    except Exception as exc:
        log_error("job_status_write_failed", exc, job_id=job_id, status=status)


async def _run_job(env, event, step, name: str, work):
    """Run `work` as one durable step and record the job's outcome."""
    job_id = event.payload.get("job_id") or ""

    @step.do(name)
    async def run_step():
        return await work()

    try:
        result = await run_step()
    except Exception as exc:
        await _record_job(env, step, job_id, "failed", str(exc)[:500])
        raise
    await _record_job(env, step, job_id, "completed")
    return result


class SpikeWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        @step.do("ping")
        async def ping():
            return {"ok": True, "step": "ping"}

        result = await ping()
        await step.sleep("brief-pause", "2 seconds")

        @step.do("pong")
        async def pong():
            return {"ok": True, "step": "pong", "prior": result}

        return await pong()


class AutopilotWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        @step.do("run-autopilot")
        async def run_ap():
            from neocortex.scout.autopilot import run_autopilot

            return await run_autopilot(self.env)

        return await run_ap()


class KnowledgeIndexWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        document_id = event.payload["document_id"]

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
        campaign_id = event.payload["campaign_id"]
        job_id = event.payload.get("job_id") or ""
        max_results = event.payload.get("max_results", 0)

        @step.do("run-discovery")
        async def run_discovery():
            from neocortex.scout.discovery import run_campaign_discovery

            return await run_campaign_discovery(
                self.env, campaign_id, job_id, max_results, research=False
            )

        try:
            result = await run_discovery()
        except Exception as exc:
            await _record_job(self.env, step, job_id, "failed", str(exc)[:500])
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
        @step.do(
            f"research-{business_id}",
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )
        async def research():
            from neocortex.db.d1 import D1
            from neocortex.db.repos.business_research import BusinessResearchRepo
            from neocortex.db.repos.businesses import BusinessesRepo
            from neocortex.scout.research import run_business_research

            await run_business_research(self.env, business_id)
            db = D1(self.env.DB)
            business = await BusinessesRepo(db).get(business_id) or {}
            row = await BusinessResearchRepo(db).get_by_business_id(business_id) or {}
            status = business.get("lifecycle_status") or ""
            return {
                "business_id": business_id,
                "qualified": status in ("qualified", "outreach_ready"),
                "readable": row.get("research_status") == "completed",
                "city": business.get("city") or "",
            }

        return research

    def _spare_step(self, step, campaign_id, candidate):
        from neocortex.scout.discovery import candidate_key

        key = "".join(
            ch if ch.isalnum() or ch in "-_" else "_"
            for ch in (candidate_key(candidate) or "spare")
        )[:80]

        @step.do(
            f"spare-{key}",
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )
        async def use_spare():
            from neocortex.db.d1 import D1
            from neocortex.db.repos.business_research import BusinessResearchRepo
            from neocortex.db.repos.businesses import BusinessesRepo
            from neocortex.scout.discovery import attach_spare_candidate
            from neocortex.scout.research import run_business_research

            attached = await attach_spare_candidate(self.env, campaign_id, candidate)
            business_id = attached["business_id"]
            if attached.get("website_url"):
                await run_business_research(self.env, business_id)
            db = D1(self.env.DB)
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

        return use_spare

    def _dossier_step(self, step, business_id, campaign_id):
        @step.do(
            f"dossier-{business_id}",
            config={"retries": {"limit": 1, "delay": "10 seconds"}},
        )
        async def dossier():
            from neocortex.scout.dossier import run_generate_dossier

            await run_generate_dossier(self.env, business_id, campaign_id)
            return {"business_id": business_id}

        return dossier


class ResearchWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        business_id = event.payload["business_id"]
        force = event.payload.get("force", False)

        async def work():
            from neocortex.scout.research import run_business_research

            return await run_business_research(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-research", work)


class AnalyzeWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        business_id = event.payload["business_id"]
        force = event.payload.get("force", False)

        async def work():
            from neocortex.scout.analysis import run_business_analysis

            return await run_business_analysis(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-analyze", work)


class EnrichWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        business_id = event.payload["business_id"]
        force = event.payload.get("force", False)

        async def work():
            from neocortex.scout.enrichment_service import run_business_enrichment

            return await run_business_enrichment(self.env, business_id, force)

        return await _run_job(self.env, event, step, "run-enrich", work)


class DossierWorkflow(WorkflowEntrypoint):
    async def run(self, event, step):
        business_id = event.payload["business_id"]
        force = event.payload.get("force", False)
        campaign_id = event.payload.get("campaign_id", "")

        async def work():
            from neocortex.scout.dossier import run_generate_dossier

            return await run_generate_dossier(
                self.env, business_id, campaign_id=campaign_id, force=force
            )

        return await _run_job(self.env, event, step, "run-dossier", work)
