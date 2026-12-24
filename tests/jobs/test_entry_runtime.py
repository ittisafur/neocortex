"""Workflow step SQL scrubbing, fetch re-raise, and payload/step contracts."""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.session import Database

_ROOT = Path(__file__).resolve().parents[2]
_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_entry_runtime", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import app as _fastapi_app  # noqa: E402  — stubs workers.Blob for app import


def _sql_error() -> OperationalError:
    return OperationalError(
        "SELECT users.email FROM users WHERE users.id = ?",
        {},
        Exception("no such column: users.missing"),
    )


class _CrossingStep:
    """Mimic workers-py: a step exception is rebuilt from the formatted traceback."""

    def __init__(self) -> None:
        self.names: list[str] = []
        self.configs: list[object] = []

    def do(self, name, *, config=None):
        def decorator(fn):
            async def run():
                self.names.append(name)
                self.configs.append(config)
                try:
                    return json.loads(json.dumps(await fn()))
                except Exception:
                    raise Exception(traceback.format_exc()) from None

            return run

        return decorator

    async def sleep(self, *_args, **_kwargs):
        return None


def _load_entry(monkeypatch):
    workers = sys.modules.get("workers")
    if workers is None:
        workers = types.ModuleType("workers")
        sys.modules["workers"] = workers

    class _Entrypoint:
        def __init__(self, env=None, *args, **kwargs):
            self.env = env if env is not None else kwargs.get("env")

    monkeypatch.setattr(workers, "WorkerEntrypoint", _Entrypoint, raising=False)
    monkeypatch.setattr(workers, "WorkflowEntrypoint", _Entrypoint, raising=False)
    monkeypatch.setattr(workers, "asgi", SimpleNamespace(fetch=None), raising=False)
    spec = importlib.util.spec_from_file_location(
        "entry_runtime", _ROOT / "src/entry.py"
    )
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    return entry


def _env():
    engine = _support.make_engine()
    binding = _support.make_binding(engine)
    return SimpleNamespace(DB=binding, _conn=binding._conn, _engine=engine)


@pytest.mark.asyncio
async def test_workflow_step_js_boundary_hides_sql(monkeypatch, capsys):
    entry = _load_entry(monkeypatch)
    env = _env()
    jobs = JobsRepo(Database(env.DB))
    job_id = await jobs.create(id="job-sql", type="knowledge_index")

    async def boom(*_args, **_kwargs):
        raise _sql_error()

    monkeypatch.setattr("neocortex.knowledge.ingestion.process_document", boom)

    step = _CrossingStep()
    event = SimpleNamespace(payload={"document_id": "doc-1", "job_id": job_id})
    with pytest.raises(Exception) as caught:
        await entry.KnowledgeIndexWorkflow(env).run(event, step)

    raised = str(caught.value)
    logged = capsys.readouterr().err
    job = await jobs.get(job_id)
    assert job is not None
    assert "[SQL:" not in raised
    assert "SELECT users.email" not in raised
    assert "[SQL:" not in logged
    assert "SELECT users.email" not in logged
    assert "[SQL:" not in (job.get("error") or "")
    assert "SELECT users.email" not in (job.get("error") or "")
    assert "no such column: users.missing" in (job.get("error") or "")
    assert job["status"] == "failed"
    assert "process-document" in step.names
    assert "record-job-status" in step.names


@pytest.mark.asyncio
async def test_workflow_payload_fields_and_step_names(monkeypatch):
    entry = _load_entry(monkeypatch)
    env = _env()
    seen: dict[str, object] = {}

    async def research(_env, business_id, force=False):
        seen["research"] = {"business_id": business_id, "force": force}
        return {"ok": True}

    async def analyze(_env, business_id, force=False):
        seen["analyze"] = {"business_id": business_id, "force": force}
        return {"ok": True}

    async def lead_brief(_env, business_id, force=False, mode="brief", angle_id=""):
        seen["lead_brief"] = {
            "business_id": business_id,
            "force": force,
            "mode": mode,
            "angle_id": angle_id,
        }
        return {"ok": True}

    async def dossier(_env, business_id, campaign_id="", force=False):
        seen["dossier"] = {
            "business_id": business_id,
            "campaign_id": campaign_id,
            "force": force,
        }
        return {"ok": True}

    async def discover(_env, campaign_id, job_id, max_results, research=False):
        seen["discover"] = {
            "campaign_id": campaign_id,
            "job_id": job_id,
            "max_results": max_results,
            "research": research,
        }
        return {
            "created": 0,
            "linked_existing": 0,
            "wanted": 0,
            "research_targets": [],
            "unfinished_targets": [],
            "spare_candidates": [],
        }

    async def process_document(_env, document_id):
        seen["document_id"] = document_id

    monkeypatch.setattr("neocortex.scout.research.run_business_research", research)
    monkeypatch.setattr("neocortex.scout.analysis.run_business_analysis", analyze)
    monkeypatch.setattr("neocortex.scout.brief_runner.run_lead_brief", lead_brief)
    monkeypatch.setattr("neocortex.scout.dossier.run_generate_dossier", dossier)
    monkeypatch.setattr("neocortex.scout.discovery.run_campaign_discovery", discover)
    monkeypatch.setattr("neocortex.knowledge.ingestion.process_document", process_document)

    jobs = JobsRepo(Database(env.DB))
    research_job = await jobs.create(id="jr", type="research_business")
    analyze_job = await jobs.create(id="ja", type="analyze_business")
    dossier_job = await jobs.create(id="jd", type="generate_dossier")
    brief_job = await jobs.create(id="jb", type="lead_brief")
    knowledge_job = await jobs.create(id="jk", type="knowledge_index")
    discover_job = await jobs.create(id="jc", type="discover_campaign")

    research_step = _CrossingStep()
    await entry.ResearchWorkflow(env).run(
        SimpleNamespace(
            payload={"business_id": "b1", "force": True, "job_id": research_job}
        ),
        research_step,
    )
    analyze_step = _CrossingStep()
    await entry.AnalyzeWorkflow(env).run(
        SimpleNamespace(
            payload={"business_id": "b2", "force": True, "job_id": analyze_job}
        ),
        analyze_step,
    )
    brief_step = _CrossingStep()
    await entry.LeadBriefWorkflow(env).run(
        SimpleNamespace(
            payload={
                "business_id": "b4",
                "force": True,
                "mode": "pitch",
                "angle_id": "a1",
                "job_id": brief_job,
            }
        ),
        brief_step,
    )
    dossier_step = _CrossingStep()
    await entry.DossierWorkflow(env).run(
        SimpleNamespace(
            payload={
                "business_id": "b3",
                "force": True,
                "campaign_id": "camp-9",
                "job_id": dossier_job,
            }
        ),
        dossier_step,
    )
    knowledge_step = _CrossingStep()
    await entry.KnowledgeIndexWorkflow(env).run(
        SimpleNamespace(payload={"document_id": "doc-9", "job_id": knowledge_job}),
        knowledge_step,
    )
    discover_step = _CrossingStep()
    await entry.DiscoveryWorkflow(env).run(
        SimpleNamespace(
            payload={
                "campaign_id": "camp-1",
                "job_id": discover_job,
                "max_results": 7,
            }
        ),
        discover_step,
    )

    assert seen["research"] == {"business_id": "b1", "force": True}
    assert seen["analyze"] == {"business_id": "b2", "force": True}
    assert seen["lead_brief"] == {
        "business_id": "b4",
        "force": True,
        "mode": "pitch",
        "angle_id": "a1",
    }
    assert brief_step.names[0] == "run-lead-brief"
    assert seen["dossier"] == {
        "business_id": "b3",
        "campaign_id": "camp-9",
        "force": True,
    }
    assert seen["document_id"] == "doc-9"
    assert seen["discover"]["max_results"] == 7
    assert seen["discover"]["campaign_id"] == "camp-1"
    assert research_step.names[0] == "run-research"
    assert analyze_step.names[0] == "run-analyze"
    assert dossier_step.names[0] == "run-dossier"
    assert knowledge_step.names[0] == "process-document"
    assert discover_step.names[0] == "run-discovery"
    research_cfg = {
        "retries": {"limit": 1, "delay": "10 seconds"},
    }
    recorded = _CrossingStep()
    workflow = entry.DiscoveryWorkflow(env)
    workflow.env = env
    try:
        await workflow._research_step(recorded, "b1")()
    except Exception:
        # Research itself may fail on an empty DB; the step registration is the contract.
        pass
    assert recorded.names == ["research-b1"]
    assert recorded.configs == [research_cfg]


@pytest.mark.asyncio
async def test_fetch_reraises_sqlalchemy_without_sql_and_still_logs(
    monkeypatch, capsys
):
    entry = _load_entry(monkeypatch)
    env = _env()
    env.DB._conn.execute("DROP TABLE sessions")

    async def asgi_fetch(fastapi_app, request, asgi_env, _ctx):
        path = request.url.split("?", 1)[0]
        if "://" in path:
            path = "/" + path.split("/", 3)[-1]
        headers = []
        cookie = getattr(request, "headers", {}).get("cookie")
        if cookie:
            headers.append((b"cookie", cookie.encode("latin-1")))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": headers,
            "client": ("testclient", 50000),
            "server": ("test", 80),
            "env": asgi_env,
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(_message):
            return None

        await fastapi_app(scope, receive, send)
        raise AssertionError("expected the app to re-raise the DB error")

    monkeypatch.setattr(entry.asgi, "fetch", asgi_fetch)

    class _Req:
        url = "https://worker.test/api/auth/me"
        method = "GET"
        headers = {"cookie": "session=tok"}

    worker = entry.Default()
    worker.env = env
    worker.ctx = None
    with pytest.raises(RuntimeError) as caught:
        await worker.fetch(_Req())

    text = str(caught.value)
    logged = capsys.readouterr().err
    assert "[SQL:" not in text
    assert "SELECT sessions" not in text
    assert "no such table: sessions" in text
    assert "request_failed" in logged
    assert "[SQL:" not in logged
    assert "SELECT sessions" not in logged
    assert _fastapi_app is not None


def test_entry_adopts_domain_workflow_payload_models(monkeypatch):
    from neocortex.knowledge.schemas import parse_knowledge_index_payload
    from neocortex.scout.pipeline_schemas import (
        BusinessWorkflowPayload,
        DiscoveryWorkflowPayload,
    )

    entry = _load_entry(monkeypatch)
    assert entry.parse_knowledge_index_payload is parse_knowledge_index_payload
    assert entry.DiscoveryWorkflowPayload is DiscoveryWorkflowPayload
    assert entry.BusinessWorkflowPayload is BusinessWorkflowPayload
