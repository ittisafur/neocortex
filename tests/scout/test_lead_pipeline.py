"""End-to-end lead pipeline: the real Workflow classes from `src/entry.py`
against a SQLite database built from every migration. Only the network edge
(HTTP fetch, LLM, Workflow scheduler) is faked."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scout_fakes import FakeRawD1Binding
import neocortex.scout.ai_analysis as ai_analysis
import neocortex.scout.dossier as dossier
import neocortex.scout.enrichment.hunter as hunter
import neocortex.scout.enrichment.pdl as pdl
import neocortex.scout.gbp_claim as gbp_claim
import neocortex.scout.providers.google_places as google_places
import neocortex.scout.website_fetcher as website_fetcher
from neocortex.db.session import Database
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.jobs import JobsRepo
from neocortex.scout.enrichment.provider_throttle import MemoryKv

_ROOT = Path(__file__).resolve().parents[2]
_ICP = {"target_industries": ["HVAC"], "disqualifiers": ["franchise"]}


class _Headers(dict):
    def get(self, key, default=None):
        return super().get(key.lower(), default)


class _Res:
    def __init__(self, body="", status=200, content_type="text/html"):
        self.status = status
        self._body = body
        self.headers = _Headers({"content-type": content_type})

    async def text(self):
        return self._body

    async def json(self):
        return json.loads(self._body)


def _json(data, status=200):
    return _Res(json.dumps(data), status, "application/json")


def _place(n, name, site):
    return {
        "id": f"pl{n}",
        "displayName": {"text": name},
        "websiteUri": site,
        "nationalPhoneNumber": f"(512) 555-010{n}",
        "formattedAddress": f"{n} Main St",
    }


class _Step:
    """Runs steps inline; like the real engine, results must serialise and a
    step function may not take unknown parameters."""

    def __init__(self):
        self.names: list[str] = []

    def do(self, name, *, config=None):
        def decorator(fn):
            async def run():
                assert name not in self.names, f"duplicate step {name}"
                self.names.append(name)
                return json.loads(json.dumps(await fn()))

            return run

        return decorator


@pytest.fixture
def world(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    for path in sorted((_ROOT / "infra" / "migrations").glob("*.sql")):
        conn.executescript(path.read_text())

    env = SimpleNamespace(
        DB=FakeRawD1Binding(conn),
        CACHE=MemoryKv(),
        GOOGLE_MAPS_API_KEY="k",
        PDL_API_KEY="k",
        HUNTER_API_KEY="k",
    )
    w = SimpleNamespace(
        conn=conn,
        env=env,
        db=Database(env.DB),
        calls=[],
        prompts=[],
        places_status=200,
        dossier_down=False,
        places=[
            _place(1, "Match HVAC", "https://match.test"),
            _place(2, "Wrong Bakery", "https://bakery.test"),
            _place(3, "Dead Site", "https://dead.test"),
        ],
    )

    async def fetch(url, **_kw):
        w.calls.append(url)
        if "places.googleapis.com" in url:
            return _json({"places": w.places}, w.places_status)
        for host, status in (
            ("peopledatalabs", 400),
            ("hunter.io", 401),
        ):
            if host in url:
                return _json({"error": "refused"}, status)
        for host in ("match.test", "bakery.test"):
            if url == f"https://{host}/":
                return _Res(
                    f"<title>{host}</title><a href='mailto:info@{host}'>Mail</a>"
                )
        return _Res("", 404)

    for module in (
        google_places,
        website_fetcher,
        gbp_claim,
        pdl,
        hunter,
    ):
        monkeypatch.setattr(module, "fetch", fetch)

    async def dossier_chat(_env, **_kw):
        if w.dossier_down:
            raise RuntimeError("LLM down")
        return json.dumps({"angle": "Booking", "call_opener": "Hi"}), {}

    monkeypatch.setattr(dossier, "chat_complete", dossier_chat)

    async def chat_complete(_env, *, messages, **_kw):
        request = json.loads(messages[-1]["content"])
        w.prompts.append(request)
        fit = 10 if "Bakery" in request["business"] else 95
        return (
            json.dumps(
                {
                    "summary": "s",
                    "icp_fit": {"score": fit, "disqualified": False, "reason": "r"},
                }
            ),
            {},
        )

    monkeypatch.setattr(ai_analysis, "chat_complete", chat_complete)

    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda *_a: real_sleep(0))

    class _Entrypoint:
        def __init__(self, env):
            self.env = env

    workers = sys.modules["workers"]
    monkeypatch.setattr(workers, "WorkerEntrypoint", _Entrypoint, raising=False)
    monkeypatch.setattr(workers, "WorkflowEntrypoint", _Entrypoint, raising=False)
    if not hasattr(workers, "asgi"):
        monkeypatch.setattr(workers, "asgi", SimpleNamespace(), raising=False)
    spec = importlib.util.spec_from_file_location("entry_e2e", _ROOT / "src/entry.py")
    w.entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w.entry)
    yield w
    conn.close()


async def _discover(w):
    campaign = await CampaignsRepo(w.db).create(
        name="C",
        industry="HVAC",
        geography={"country": "US"},
        filters={"max_results": 10},
        atlas_icp_json=json.dumps(_ICP),
    )
    jobs = JobsRepo(w.db)
    job_id = await jobs.create(
        type="discover_campaign", entity_type="campaign", entity_id=campaign["id"]
    )
    step = _Step()
    event = SimpleNamespace(payload={"campaign_id": campaign["id"], "job_id": job_id})
    error = None
    try:
        await w.entry.DiscoveryWorkflow(w.env).run(event, step)
    except Exception as exc:
        error = exc
    return campaign["id"], await jobs.get(job_id), step, error


def _lead(w, name):
    return dict(
        w.conn.execute(
            """
            SELECT b.id, b.lifecycle_status, ls.overall_score, r.research_status,
              (SELECT group_concat(c.email, '') FROM contacts c
                WHERE c.business_id = b.id) AS emails
            FROM businesses b
            LEFT JOIN lead_scores ls ON ls.business_id = b.id
            LEFT JOIN business_research r ON r.business_id = b.id
            WHERE b.name = ?
            """,
            (name,),
        ).fetchone()
    )


@pytest.mark.asyncio
async def test_icp_to_qualified_lead_with_every_paid_provider_down(world):
    campaign_id, job, step, error = await _discover(world)

    assert error is None
    assert job["status"] == "completed"  # nobody polled
    assert len([n for n in step.names if n.startswith("research-")]) == 3

    match = _lead(world, "Match HVAC")
    assert match["lifecycle_status"] == "outreach_ready"  # notes are written
    assert match["overall_score"] >= 60
    assert match["emails"] == "info@match.test"

    notes = world.conn.execute("SELECT business_id, angle FROM lead_dossiers").fetchall()
    assert [tuple(n) for n in notes] == [(match["id"], "Booking")]  # qualified only

    wrong = _lead(world, "Wrong Bakery")
    assert wrong["overall_score"] < 60
    assert wrong["lifecycle_status"] == "contact_found"

    dead = _lead(world, "Dead Site")
    assert dead["research_status"] == "failed"
    assert dead["overall_score"] is None

    stats = await CampaignsRepo(world.db).get_stats(campaign_id)
    assert stats["qualified_leads"] == 1
    assert stats["jobs_pending"] == 0


@pytest.mark.asyncio
async def test_icp_reaches_the_judge_without_the_search_term(world):
    await _discover(world)
    assert world.prompts[0]["target_customer"]["disqualifiers"] == ["franchise"]
    assert "industry" not in world.prompts[0]


@pytest.mark.asyncio
async def test_rejected_provider_keys_are_not_retried_for_every_lead(world):
    await _discover(world)
    assert len([u for u in world.calls if "hunter.io" in u]) == 1


@pytest.mark.asyncio
async def test_failed_notes_keep_the_lead_qualified(world):
    world.dossier_down = True
    _, job, _, error = await _discover(world)
    assert error is None
    assert job["status"] == "completed"
    assert _lead(world, "Match HVAC")["lifecycle_status"] == "qualified"


@pytest.mark.asyncio
async def test_rerun_finishes_leads_an_earlier_run_left_unscored(world):
    campaign_id, _, _, _ = await _discover(world)
    lead_id = _lead(world, "Match HVAC")["id"]
    world.conn.execute("DELETE FROM lead_scores WHERE business_id = ?", (lead_id,))
    world.places = []  # the search no longer returns it
    event = SimpleNamespace(payload={"campaign_id": campaign_id, "job_id": ""})
    await world.entry.DiscoveryWorkflow(world.env).run(event, _Step())
    assert _lead(world, "Match HVAC")["overall_score"] >= 60


@pytest.mark.asyncio
async def test_a_run_does_not_switch_autopilot_on(world):
    campaign_id, _, _, _ = await _discover(world)
    repo = CampaignsRepo(world.db)
    assert (await repo.get(campaign_id))["status"] == "active"  # was a draft

    await repo.update_status(campaign_id, "ACTIVE")
    world.conn.execute("UPDATE campaigns SET autopilot_enabled = 1")
    event = SimpleNamespace(payload={"campaign_id": campaign_id, "job_id": ""})
    await world.entry.DiscoveryWorkflow(world.env).run(event, _Step())
    assert await repo.list_autopilot_campaigns() == []


@pytest.mark.asyncio
async def test_failed_discovery_marks_job_failed_with_reason(world):
    world.places_status = 403
    _, job, _, error = await _discover(world)
    assert error is not None
    assert job["status"] == "failed"
    assert "403" in job["error"]


@pytest.mark.asyncio
async def test_forced_research_keeps_later_lifecycle(world):
    await _discover(world)
    lead_id = _lead(world, "Match HVAC")["id"]
    world.conn.execute(
        "UPDATE businesses SET lifecycle_status = 'outreach_ready' WHERE id = ?",
        (lead_id,),
    )
    event = SimpleNamespace(payload={"business_id": lead_id, "force": True})
    await world.entry.ResearchWorkflow(world.env).run(event, _Step())
    assert _lead(world, "Match HVAC")["lifecycle_status"] == "outreach_ready"


@pytest.mark.asyncio
async def test_lead_joining_another_campaign_is_rescored(world):
    await _discover(world)
    first = len(world.prompts)
    await _discover(world)  # same businesses, new campaign
    assert len(world.prompts) == first + 2


@pytest.mark.asyncio
async def test_dead_job_does_not_block_new_discovery(world):
    jobs = JobsRepo(world.db)
    job_id = await jobs.create(
        type="discover_campaign", entity_type="campaign", entity_id="c1"
    )
    key = {"type": "discover_campaign", "entity_type": "campaign", "entity_id": "c1"}
    assert (await jobs.find_active(**key))["id"] == job_id
    world.conn.execute("UPDATE jobs SET created_at = '2026-01-01T00:00:00+00:00'")
    assert await jobs.find_active(**key) is None


def test_status_migration_leaves_campaigns_alone(world):
    world.conn.execute(
        "INSERT INTO businesses (id, name, lifecycle_status, created_at, updated_at)"
        " VALUES ('old', 'Old', 'OUTREACH_READY', '', '')"
    )
    world.conn.execute(
        "INSERT INTO campaigns (id, name, industry, status, created_at, updated_at)"
        " VALUES ('old', 'Old', 'x', 'ACTIVE', '', '')"
    )
    world.conn.executescript(
        (_ROOT / "infra/migrations/0017_lowercase_statuses.sql").read_text()
    )
    assert _lead(world, "Old")["lifecycle_status"] == "outreach_ready"
    status = world.conn.execute("SELECT status FROM campaigns").fetchone()[0]
    assert status == "ACTIVE"  # lowercasing would restart paid autopilot runs


@pytest.mark.asyncio
async def test_old_score_of_a_now_unreadable_site_is_not_qualified(world):
    campaign_id, _, _, _ = await _discover(world)
    repo = CampaignsRepo(world.db)
    assert (await repo.get_stats(campaign_id))["qualified_leads"] == 1
    world.conn.execute("UPDATE business_research SET research_status = 'failed'")
    # Qualified now follows the lead stage, not the old score or a failed re-read.
    assert (await repo.get_stats(campaign_id))["qualified_leads"] == 1


@pytest.mark.asyncio
async def test_unreadable_site_is_replaced_by_a_spare(world):
    world.places = [
        _place(1, "Dead Site", "https://dead.test"),
        _place(2, "Match HVAC", "https://match.test"),
        _place(3, "Spare HVAC", "https://spare.test"),
    ]

    async def fetch(url, **_kw):
        world.calls.append(url)
        if "places.googleapis.com" in url:
            return _json({"places": world.places}, world.places_status)
        if url == "https://match.test/" or url == "https://spare.test/":
            host = "match.test" if "match" in url else "spare.test"
            return _Res(f"<title>{host}</title><a href='mailto:info@{host}'>Mail</a>")
        return _Res("", 404)

    import neocortex.scout.website_fetcher as website_fetcher
    import neocortex.scout.providers.google_places as google_places

    website_fetcher.fetch = fetch
    google_places.fetch = fetch

    campaign = await CampaignsRepo(world.db).create(
        name="C",
        industry="HVAC",
        geography={"country": "US"},
        filters={"max_results": 2},
        atlas_icp_json=json.dumps(_ICP),
    )
    step = _Step()
    event = SimpleNamespace(
        payload={"campaign_id": campaign["id"], "job_id": "", "max_results": 2}
    )
    await world.entry.DiscoveryWorkflow(world.env).run(event, step)

    dead = _lead(world, "Dead Site")
    spare = _lead(world, "Spare HVAC")
    assert dead["research_status"] == "failed"
    assert spare["research_status"] == "completed"
    assert any(n.startswith("spare-") for n in step.names)
    listed = world.conn.execute(
        "SELECT COUNT(*) FROM campaign_leads WHERE campaign_id = ?",
        (campaign["id"],),
    ).fetchone()[0]
    assert listed == 3  # blocked lead stays for manual review


def _host_place(n: int) -> dict:
    return _place(n, f"Biz {n}", f"https://h{n}.test")


async def _run_n(world, *, n: int, places: list, blocked: set[int]):
    async def fetch(url, **_kw):
        world.calls.append(url)
        if "places.googleapis.com" in url:
            return _json({"places": places}, world.places_status)
        for i in range(1, len(places) + 1):
            if url == f"https://h{i}.test/" and i not in blocked:
                return _Res(f"<title>h{i}</title><a href='mailto:info@h{i}.test'>Mail</a>")
        return _Res("", 404)

    website_fetcher.fetch = fetch
    google_places.fetch = fetch
    campaign = await CampaignsRepo(world.db).create(
        name="C",
        industry="HVAC",
        geography={"country": "US"},
        filters={"max_results": n},
        atlas_icp_json=json.dumps(_ICP),
    )
    step = _Step()
    event = SimpleNamespace(
        payload={"campaign_id": campaign["id"], "job_id": "", "max_results": n}
    )
    await world.entry.DiscoveryWorkflow(world.env).run(event, step)
    leads = world.conn.execute(
        "SELECT COUNT(*) FROM campaign_leads WHERE campaign_id = ?",
        (campaign["id"],),
    ).fetchone()[0]
    researched = world.conn.execute("SELECT COUNT(*) FROM business_research").fetchone()[0]
    businesses = world.conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    return campaign["id"], step, leads, researched, businesses


@pytest.mark.asyncio
async def test_ten_readable_of_twenty_attach_and_research_ten(world):
    places = [_host_place(i) for i in range(1, 21)]
    _cid, step, leads, researched, businesses = await _run_n(
        world, n=10, places=places, blocked=set()
    )
    assert leads == 10
    assert researched == 10
    assert businesses == 10
    assert len([n for n in step.names if n.startswith("research-")]) == 10
    assert not any(n.startswith("spare-") for n in step.names)


@pytest.mark.asyncio
async def test_three_blocked_sites_use_three_spares(world):
    places = [_host_place(i) for i in range(1, 21)]
    _cid, step, leads, researched, businesses = await _run_n(
        world, n=10, places=places, blocked={1, 2, 3}
    )
    assert leads == 13
    assert researched == 13
    assert businesses == 13
    assert len([n for n in step.names if n.startswith("spare-")]) == 3


@pytest.mark.asyncio
async def test_spares_run_out_when_too_many_sites_block(world):
    places = [_host_place(i) for i in range(1, 4)]
    _cid, _step, leads, researched, businesses = await _run_n(
        world, n=2, places=places, blocked={1, 2, 3}
    )
    assert leads == 3
    assert researched == 3
    assert businesses == 3
