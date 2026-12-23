"""Generic "jobs" HTTP routes — Phase 0e.

This module is the one place any domain (Atlas/Scout/Voice, later) needs to
touch to let a Cloudflare Workflow run be polled by a stable job id, instead
of each domain reinventing a job-status endpoint. It generalizes the
one-off `/api/spike/workflow` endpoint in `src/entry.py` (left untouched —
see that file's docstring) into a reusable pattern:

    POST /api/jobs/spike   -> creates a `jobs` row + a SPIKE_WORKFLOW
                              instance, links them, returns the job id.
    GET  /api/jobs/{id}    -> looks up the job, and if it has a live
                              Workflow instance, refreshes its status from
                              the Workflow binding before responding.

Only this module (within `neocortex.jobs`) imports `neocortex.db.d1` /
`neocortex.db.repos.jobs` and `workers.Response` — kept lightweight and
stdlib-only beyond those two in-repo imports so it's cheap for `entry.py`
to lazily import per the cold-start budget explained in that file's
docstring.
"""

from __future__ import annotations

import json

from workers import Response

from neocortex.auth.middleware import require_operator_auth
from neocortex.db.d1 import D1, _to_py
from neocortex.db.repos.jobs import JobsRepo

# Maps a job `type` string to the `env` attribute name of the Workflow
# binding that runs it. Atlas/Scout/Voice phases will add their own entries
# here as they introduce new Workflow classes/bindings — this registry is
# the only place that needs to grow, not the routing logic below.
_WORKFLOW_BINDINGS = {
    "spike": "SPIKE_WORKFLOW",
    "autopilot": "AUTOPILOT_WORKFLOW",
    "knowledge_index": "KNOWLEDGE_INDEX_WORKFLOW",
    "discover_campaign": "DISCOVERY_WORKFLOW",
    "research_business": "RESEARCH_WORKFLOW",
    "analyze_business": "ANALYZE_WORKFLOW",
    "enrich_business": "ENRICH_WORKFLOW",
    "generate_dossier": "DOSSIER_WORKFLOW",
}


# Cloudflare instance status -> the job statuses the dashboard understands.
_JOB_STATUS = {
    "complete": "completed",
    "errored": "failed",
    "terminated": "failed",
    "queued": "queued",
    "running": "running",
    "waiting": "running",
    "paused": "running",
    "waitingForPause": "running",
}
_TERMINAL = ("completed", "failed")


def _json_response(body: dict, status: int = 200) -> Response:
    return Response(json.dumps(body), status=status, headers={"content-type": "application/json"})


async def handle(request, env, path: str, method: str) -> Response | None:
    """Dispatch a `/api/jobs/*` route, or return None if this module doesn't
    own `path`/`method`, so `entry.py`'s dispatch loop can try the next
    module."""
    owned = False
    if path == "/api/jobs/spike" and method == "POST":
        owned = True
    elif path.startswith("/api/jobs/") and method == "GET":
        job_id = path.removeprefix("/api/jobs/")
        if job_id and "/" not in job_id:
            owned = True
    if not owned:
        return None

    denied = await require_operator_auth(request, env)
    if denied is not None:
        return denied

    if path == "/api/jobs/spike" and method == "POST":
        return await _handle_create_spike_job(env)

    job_id = path.removeprefix("/api/jobs/")
    return await _handle_get_job(env, job_id)


async def _handle_create_spike_job(env) -> Response:
    """Demonstrates the harness end-to-end for the `spike` job type."""
    if not hasattr(env, "SPIKE_WORKFLOW"):
        return _json_response({"ok": False, "error": "SPIKE_WORKFLOW binding missing"}, status=503)

    jobs = JobsRepo(D1(env.DB))
    job_id = await jobs.create(type="spike")

    instance = await env.SPIKE_WORKFLOW.create()
    instance_id = str(getattr(instance, "id", instance))

    await jobs.set_workflow_instance(job_id, instance_id)
    await jobs.update_status(job_id, "running")

    return _json_response({"ok": True, "job_id": job_id, "workflow_instance_id": instance_id})


async def _live_workflow_status(env, job: dict) -> tuple[str, str]:
    """Best-effort fetch of a job's live status straight from its Workflow
    binding. Returns `(status, error)`, falling back to the job's
    last-known DB status/error on ANY failure (missing binding, RPC
    hiccup, unexpected shape, ...) so a transient Workflows API issue never
    turns `GET /api/jobs/{id}` into a 500.
    """
    stored = str(job.get("status") or "queued")
    fallback = (_JOB_STATUS.get(stored, stored), job.get("error", "") or "")
    if fallback[0] in _TERMINAL:
        return fallback

    binding_name = _WORKFLOW_BINDINGS.get(job.get("type", ""))
    workflow_instance_id = job.get("workflow_instance_id") or ""
    if not binding_name or not workflow_instance_id:
        return fallback

    binding = getattr(env, binding_name, None)
    if binding is None:
        return fallback

    try:
        instance = await binding.get(workflow_instance_id)
        raw_status = await instance.status()
        status_obj = _to_py(raw_status)
        if isinstance(status_obj, dict):
            status = status_obj.get("status") or fallback[0]
            error = status_obj.get("error") or ""
        else:
            status = getattr(status_obj, "status", None) or fallback[0]
            error = getattr(status_obj, "error", None) or ""
        if isinstance(error, dict):
            error = error.get("message") or json.dumps(error)
        return _JOB_STATUS.get(str(status), fallback[0]), str(error) if error else ""
    except Exception:
        return fallback


async def _handle_get_job(env, job_id: str) -> Response:
    jobs = JobsRepo(D1(env.DB))
    job = await jobs.get(job_id)
    if job is None:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    live_status, live_error = await _live_workflow_status(env, job)
    if live_status != job.get("status"):
        await jobs.update_status(job_id, live_status, error=live_error)
        job["status"] = live_status
        job["error"] = live_error

    return _json_response({"ok": True, "job": job})
