"""Review guards for SCOUT-PIPELINE: error text, query filters, and caps."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.db.repos.opportunities import OpportunitiesRepo
from neocortex.db.repos.pain_points import PainPointsRepo
from neocortex.db.session import Database
from neocortex.scout.analysis import _target_customer
from neocortex.scout.autopilot import run_autopilot
from neocortex.scout.discovery import run_campaign_discovery
from neocortex.scout.enrichment.provider_throttle import create_memory_kv
from neocortex.scout.enrichment.router import EnrichmentRouter
from neocortex.scout.enrichment_service import (
    _resolve_titles,
    recheck_unknown_emails,
    run_business_enrichment,
)
from neocortex.scout.free_tier import spend
from neocortex.scout.providers.google_places import GooglePlacesProvider, map_place
from neocortex.scout.research import run_campaign_research
from scout_fakes import FakeRawD1Binding

import importlib.util

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_SRC = Path(__file__).resolve().parents[2] / "src"
_WORKERS_STUB = """
import sys, types
workers = types.ModuleType("workers")
workers.fetch = workers.Response = workers.Blob = object
workers.WorkerEntrypoint = workers.WorkflowEntrypoint = object
workers.asgi = types.SimpleNamespace(fetch=lambda *a, **k: None)
sys.modules["workers"] = workers
"""
_support_spec = importlib.util.spec_from_file_location("review_db_support", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


def _env(**attrs: Any) -> SimpleNamespace:
    return SimpleNamespace(DB=FakeRawD1Binding(), CACHE=create_memory_kv(), **attrs)


def _install_d1_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    js = types.ModuleType("js")

    class JSON:
        @staticmethod
        def parse(payload: str) -> Any:
            if payload == "null":
                return _support.JS_NULL
            return json.loads(payload)

    js.JSON = JSON
    monkeypatch.setitem(sys.modules, "js", js)
    pyodide = sys.modules.get("pyodide") or types.ModuleType("pyodide")
    ffi = types.ModuleType("pyodide.ffi")

    def run_sync(coro: Any) -> Any:
        try:
            coro.send(None)
        except StopIteration as exc:
            return exc.value
        raise RuntimeError("D1 coroutine did not complete synchronously")

    ffi.run_sync = run_sync
    pyodide.ffi = ffi
    monkeypatch.setitem(sys.modules, "pyodide", pyodide)
    monkeypatch.setitem(sys.modules, "pyodide.ffi", ffi)


def _sqlalchemy_boom(env: Any) -> OperationalError:
    db = Database(env.DB)
    try:
        with db.session() as session:
            session.execute(text("INSERT INTO businesses (id, name) VALUES ('x', NULL)"))
    except OperationalError as exc:
        return exc
    raise AssertionError("expected a SQLAlchemy write to fail")


@pytest.mark.asyncio
async def test_enrichment_failure_stores_no_sql(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.test", website_url="https://acme.test"
    )
    env.DB._conn.execute(
        "CREATE TRIGGER boom BEFORE UPDATE ON business_enrichment "
        "WHEN NEW.enrich_status = 'completed' "
        "BEGIN SELECT RAISE(ABORT, 'boom'); END;"
    )

    class _Router:
        succeeded = {"website"}

        async def enrich_business(self, *_a, **_k):
            return []

    monkeypatch.setattr(
        "neocortex.scout.enrichment.router.create_enrichment_router",
        lambda _env: _Router(),
    )
    with pytest.raises(Exception):
        await run_business_enrichment(env, biz["id"], force=True)
    row = await BusinessEnrichmentRepo(Database(env.DB)).get_by_business_id(biz["id"])
    assert row is not None
    assert "[SQL" not in str(row.get("summary") or "")
    assert "boom" in str(row.get("summary") or "")


@pytest.mark.asyncio
async def test_autopilot_job_error_stores_no_sql(monkeypatch):
    env = _env()
    db = Database(env.DB)
    campaigns = CampaignsRepo(db)
    campaign = await campaigns.create(
        name="Auto",
        industry="hvac",
        geography={"country": "US"},
        filters={"max_results": 5},
        autopilot_enabled=True,
        autopilot_target_leads=5,
    )
    await campaigns.update_status(campaign["id"], "active")

    async def boom(*_a, **_k):
        raise _sqlalchemy_boom(env)

    monkeypatch.setattr("neocortex.scout.discovery.run_campaign_discovery", boom)
    await run_autopilot(env)
    row = env.DB._conn.execute("SELECT status, error FROM jobs").fetchone()
    assert row is not None
    assert row["status"] == "failed"
    assert "[SQL" not in str(row["error"] or "")


@pytest.mark.asyncio
async def test_spend_failure_meta_has_no_sql_and_does_not_rotate(monkeypatch):
    env = _env(HUNTER_API_KEY="k")
    env.DB._conn.execute(
        "CREATE TRIGGER boom BEFORE INSERT ON provider_usage "
        "WHEN NEW.operation = 'free_tier' "
        "BEGIN SELECT RAISE(ABORT, 'boom'); END;"
    )
    router = EnrichmentRouter(env)
    router.finders = [f for f in router.finders if f.name == "hunter"]
    router.verifiers = []
    await router.enrich_business("biz", {"domain": "acme.test", "company_name": "Acme"})
    rows = [dict(r) for r in env.DB._conn.execute("SELECT meta_json FROM provider_usage").fetchall()]
    assert rows
    meta = json.loads(rows[0]["meta_json"])
    assert "[SQL" not in str(meta.get("error") or "")
    assert meta.get("rotated") is False


@pytest.mark.asyncio
async def test_discovery_source_failure_message_has_no_sql(monkeypatch):
    env = _env(GOOGLE_MAPS_API_KEY="k")
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="C", industry="hvac", geography={"country": "US"}, filters={"max_results": 1}
    )

    async def boom(*_a, **_k):
        raise _sqlalchemy_boom(env)

    monkeypatch.setattr(GooglePlacesProvider, "search_businesses", boom)
    with pytest.raises(RuntimeError) as caught:
        await run_campaign_discovery(env, campaign["id"], "job", 1, research=False)
    assert "[SQL" not in str(caught.value)


@pytest.mark.asyncio
async def test_google_junk_rating_does_not_drop_the_next_lead(monkeypatch):
    env = _env(GOOGLE_MAPS_API_KEY="k")
    db = Database(env.DB)
    campaign = await CampaignsRepo(db).create(
        name="C",
        industry="hvac",
        geography={"country": "US", "cities": ["Austin"]},
        filters={"max_results": 2},
    )
    places = [
        {
            "id": "p1",
            "displayName": {"text": "Junk Rating Co"},
            "rating": "n/a",
            "location": {"latitude": "n/a", "longitude": "nope"},
        },
        {
            "id": "p2",
            "displayName": {"text": "Good Co"},
            "rating": 4.2,
            "location": {"latitude": 30.2, "longitude": -97.7},
        },
    ]

    class _Res:
        status = 200

        async def json(self):
            return {"places": places}

        async def text(self):
            return ""

    async def fake_fetch(*_a, **_k):
        return _Res()

    monkeypatch.setattr("neocortex.scout.providers.google_places.fetch", fake_fetch)
    monkeypatch.setattr(
        "neocortex.scout.discovery.scrape_gbp_claim_status",
        AsyncMock(return_value={"status": "unknown", "snippet": ""}),
    )
    result = await run_campaign_discovery(env, campaign["id"], "job", 2, research=False)
    assert result["created"] == 2
    rows = [dict(r) for r in env.DB._conn.execute("SELECT name, rating, latitude FROM businesses ORDER BY name").fetchall()]
    by_name = {r["name"]: r for r in rows}
    assert by_name["Junk Rating Co"]["rating"] == 0
    assert by_name["Good Co"]["rating"] == 4.2


def test_map_place_coerces_junk_coordinates_and_rating():
    mapped = map_place(
        {
            "id": "p",
            "displayName": {"text": "N"},
            "rating": "n/a",
            "location": {"latitude": "x", "longitude": "y"},
        },
        "hvac",
    )
    assert mapped["rating"] == 0
    assert mapped["latitude"] == 0
    assert mapped["longitude"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("dialect", ["sqlite", "d1"])
async def test_spend_is_one_provider_usage_statement(dialect, monkeypatch):
    statements: list[str] = []
    if dialect == "sqlite":
        binding = FakeRawD1Binding()
        conn = binding._conn
    else:
        _install_d1_runtime(monkeypatch)
        engine = _support.make_engine()
        binding = _support.make_d1_binding(engine)
        conn = binding._conn
    conn.set_trace_callback(lambda sql: statements.append(sql))
    env = SimpleNamespace(DB=binding, HUNTER_CAP="3")
    await spend(env, "hunter", 1)
    touched = [sql for sql in statements if "provider_usage" in sql.lower()]
    assert len(touched) == 1
    assert "insert" in touched[0].lower()


@pytest.mark.asyncio
async def test_recheck_update_leaves_an_unrelated_contact(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    other = await BusinessesRepo(db).create(name="Other", domain="other.test")
    await LeadScoresRepo(Database(env.DB)).upsert(
        biz["id"],
        overall_score=80,
        fit_score=80,
        need_score=80,
        timing_score=80,
        contactability_score=80,
        service_fit_score=80,
        confidence_score=80,
    )
    await LeadScoresRepo(Database(env.DB)).upsert(
        other["id"],
        overall_score=80,
        fit_score=80,
        need_score=80,
        timing_score=80,
        contactability_score=80,
        service_fit_score=80,
        confidence_score=80,
    )
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    target = await ContactsRepo(db).insert(
        biz["id"], email="ada@acme.test", email_status="unknown", enriched_at=old
    )
    unrelated = await ContactsRepo(db).insert(
        other["id"], email="bob@other.test", email_status="unknown", enriched_at=old
    )
    env.DB._conn.execute(
        "UPDATE contacts SET enriched_at = ?, updated_at = ? WHERE id IN (?, ?)",
        (old, old, target["id"], unrelated["id"]),
    )

    class _Router:
        async def verify_with_rotation(self, _biz, email, **_k):
            return "valid" if email == "ada@acme.test" else "unknown"

    monkeypatch.setattr(
        "neocortex.scout.enrichment.router.create_enrichment_router",
        lambda _env: _Router(),
    )
    result = await recheck_unknown_emails(env, limit=1)
    assert result["checked"] == 1
    kept = (await ContactsRepo(db).list_for_business(other["id"]))[0]
    assert kept["email_status"] == "unknown"
    assert kept["id"] == unrelated["id"]


@pytest.mark.asyncio
async def test_recheck_skips_stale_and_manual_and_prefers_oldest(monkeypatch):
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    await LeadScoresRepo(Database(env.DB)).upsert(
        biz["id"],
        overall_score=80,
        fit_score=80,
        need_score=80,
        timing_score=80,
        contactability_score=80,
        service_fit_score=80,
        confidence_score=80,
    )
    older = (datetime.now(timezone.utc) - timedelta(hours=40)).isoformat()
    newer = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    first = await ContactsRepo(db).insert(
        biz["id"], email="old@acme.test", email_status="unknown", enriched_at=older
    )
    second = await ContactsRepo(db).insert(
        biz["id"], email="new@acme.test", email_status="unknown", enriched_at=newer
    )
    stale = await ContactsRepo(db).insert(
        biz["id"], email="stale@acme.test", email_status="unknown", enriched_at=older
    )
    manual = await ContactsRepo(db).insert(
        biz["id"], email="manual@acme.test", email_status="unknown", enriched_at=older
    )
    env.DB._conn.execute(
        "UPDATE contacts SET enriched_at = ?, updated_at = ? WHERE business_id = ?",
        (older, older, biz["id"]),
    )
    env.DB._conn.execute(
        "UPDATE contacts SET enriched_at = ?, updated_at = ? WHERE id = ?",
        (newer, newer, second["id"]),
    )
    env.DB._conn.execute("UPDATE contacts SET stale = 1 WHERE id = ?", (stale["id"],))
    env.DB._conn.execute(
        "UPDATE contacts SET manual_override = 1 WHERE id = ?", (manual["id"],)
    )

    seen: list[str] = []

    class _Router:
        async def verify_with_rotation(self, _biz, email, **_k):
            seen.append(email)
            return "valid"

    monkeypatch.setattr(
        "neocortex.scout.enrichment.router.create_enrichment_router",
        lambda _env: _Router(),
    )
    result = await recheck_unknown_emails(env, limit=1)
    assert result["checked"] == 1
    assert seen == ["old@acme.test"]
    assert first["id"]


@pytest.mark.asyncio
async def test_newest_campaign_wins_for_titles_target_and_dossier(monkeypatch):
    env = _env()
    db = Database(env.DB)
    campaigns = CampaignsRepo(db)
    leads = CampaignLeadsRepo(db)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    older = await campaigns.create(
        name="Old",
        industry="old-industry",
        geography={"country": "US"},
        filters={"target_decision_makers": ["Old Title"]},
        description="old campaign",
    )
    newer = await campaigns.create(
        name="New",
        industry="new-industry",
        geography={"country": "US"},
        filters={"target_decision_makers": ["New Title"]},
        description="new campaign",
    )
    await leads.attach(campaign_id=older["id"], business_id=biz["id"])
    await leads.attach(campaign_id=newer["id"], business_id=biz["id"])
    env.DB._conn.execute(
        "UPDATE campaign_leads SET added_at = ? WHERE campaign_id = ?",
        ("2020-01-01T00:00:00+00:00", older["id"]),
    )
    env.DB._conn.execute(
        "UPDATE campaign_leads SET added_at = ? WHERE campaign_id = ?",
        ("2026-01-01T00:00:00+00:00", newer["id"]),
    )
    titles = await _resolve_titles(Database(env.DB), biz["id"])
    assert titles == ["New Title"]
    target = await _target_customer(Database(env.DB), biz["id"])
    assert target["campaign_industry"] == "new-industry"

    from neocortex.scout.dossier import run_generate_dossier

    await LeadScoresRepo(Database(env.DB)).upsert(
        biz["id"],
        overall_score=80,
        fit_score=80,
        need_score=80,
        timing_score=80,
        contactability_score=80,
        service_fit_score=80,
        confidence_score=80,
    )
    await BusinessResearchRepo(Database(env.DB)).upsert(
        biz["id"], research_status="completed", researched_at=datetime.now(timezone.utc).isoformat()
    )

    async def fake_chat(*_a, **_k):
        return (
            json.dumps(
                {
                    "angle": "hello",
                    "call_opener": "Hi there",
                    "email_snippet": "Hi there",
                    "talk_track": ["one", "two", "three"],
                }
            ),
            {},
        )

    monkeypatch.setattr("neocortex.scout.dossier.chat_complete", fake_chat)
    result = await run_generate_dossier(env, biz["id"], force=True)
    assert result["dossier"]["campaign_id"] == newer["id"]


@pytest.mark.asyncio
async def test_autopilot_honours_lifecycle_and_campaign_filters(monkeypatch):
    env = _env()
    db = Database(env.DB)
    campaigns = CampaignsRepo(db)
    campaign = await campaigns.create(
        name="Auto",
        industry="hvac",
        geography={"country": "US"},
        filters={"max_results": 5},
        autopilot_enabled=True,
        autopilot_target_leads=10,
        autopilot_min_score=0.55,
    )
    await campaigns.update_status(campaign["id"], "active")
    other = await campaigns.create(
        name="Other",
        industry="hvac",
        geography={"country": "US"},
        filters={},
        autopilot_enabled=False,
    )
    now = datetime.now(timezone.utc).isoformat()
    for bid, life, camp in (
        ("biz_ok", "qualified", campaign["id"]),
        ("biz_life", "discovered", campaign["id"]),
        ("biz_other", "qualified", other["id"]),
    ):
        env.DB._conn.execute(
            "INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (bid, bid, f"https://{bid}.example", life, now, now),
        )
        env.DB._conn.execute(
            "INSERT INTO campaign_leads (id, campaign_id, business_id, added_at) VALUES (?, ?, ?, ?)",
            (f"cl_{bid}", camp, bid, now),
        )
        env.DB._conn.execute(
            "INSERT INTO lead_scores (id, business_id, overall_score, fit_score, need_score, "
            "timing_score, contactability_score, service_fit_score, confidence_score, "
            "explanation_json, model_version, scored_at) VALUES (?, ?, 80, 0, 0, 0, 0, 0, 0, '[]', '', ?)",
            (f"ls_{bid}", bid, now),
        )

    enrich_calls: list[str] = []

    async def fake_enrich(_env, business_id, *a, **k):
        enrich_calls.append(business_id)
        return {"ok": True}

    async def fake_dossier(_env, business_id, *a, **k):
        return {"skipped": True}

    monkeypatch.setattr(
        "neocortex.scout.enrichment_service.run_business_enrichment", fake_enrich
    )
    monkeypatch.setattr("neocortex.scout.dossier.run_generate_dossier", fake_dossier)
    monkeypatch.setattr(
        "neocortex.scout.discovery.run_campaign_discovery",
        AsyncMock(return_value={"discovered": 0, "created": 0, "linked_existing": 0, "skipped_duplicates_in_batch": 0}),
    )
    await run_autopilot(env)
    assert enrich_calls == ["biz_ok"]


@pytest.mark.asyncio
async def test_reuse_verified_filters_email_and_prefers_newest():
    env = _env()
    db = Database(env.DB)
    first = await BusinessesRepo(db).create(name="Acme", domain="acme.test")
    second = await BusinessesRepo(db).create(name="Other", domain="other.test")
    older = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    newer = datetime.now(timezone.utc).isoformat()
    await ContactsRepo(db).insert(
        first["id"],
        email="ada@acme.test",
        email_status="valid",
        verified_at=older,
    )
    await ContactsRepo(db).insert(
        second["id"],
        email="ada@acme.test",
        email_status="catch_all",
        verified_at=newer,
    )
    await ContactsRepo(db).insert(
        first["id"],
        email="other@acme.test",
        email_status="valid",
        verified_at=newer,
    )
    router = EnrichmentRouter(env)
    assert await router._reuse_verified("ada@acme.test") == "catch_all"
    assert await router._reuse_verified("missing@acme.test") == ""


@pytest.mark.asyncio
async def test_campaign_research_ignores_other_campaigns(monkeypatch):
    env = _env()
    db = Database(env.DB)
    campaigns = CampaignsRepo(db)
    businesses = BusinessesRepo(db)
    leads = CampaignLeadsRepo(db)
    target = await campaigns.create(
        name="T", industry="x", geography={"country": "US"}, filters={}
    )
    other = await campaigns.create(
        name="O", industry="x", geography={"country": "US"}, filters={}
    )
    mine = await businesses.create(name="Mine", website_url="https://mine.example")
    theirs = await businesses.create(name="Theirs", website_url="https://theirs.example")
    await leads.attach(campaign_id=target["id"], business_id=mine["id"])
    await leads.attach(campaign_id=other["id"], business_id=theirs["id"])

    seen: list[str] = []

    async def fake_research(_env, business_id, force=False):
        seen.append(business_id)
        return {"ok": True}

    monkeypatch.setattr("neocortex.scout.research.run_business_research", fake_research)
    result = await run_campaign_research(env, target["id"])
    assert result["candidates"] == 1
    assert seen == [mine["id"]]


@pytest.mark.asyncio
async def test_pain_and_opportunity_inserts_are_multi_row():
    env = _env()
    db = Database(env.DB)
    biz = await BusinessesRepo(Database(env.DB)).create(name="Acme")
    statements: list[str] = []
    env.DB._conn.set_trace_callback(lambda sql: statements.append(sql))
    await PainPointsRepo(db).insert_many(
        biz["id"],
        [{"title": "A"}, {"title": "B"}, {"title": "C"}],
    )
    await OpportunitiesRepo(db).insert_many(
        biz["id"],
        [{"title": "A"}, {"title": "B"}],
    )
    pain_inserts = [s for s in statements if "insert into pain_points" in s.lower()]
    opp_inserts = [s for s in statements if "insert into opportunities" in s.lower()]
    assert len(pain_inserts) == 1
    assert len(opp_inserts) == 1


@pytest.mark.asyncio
async def test_owned_repos_round_trip_on_d1_dialect(monkeypatch):
    _install_d1_runtime(monkeypatch)
    binding = _support.make_d1_binding()
    db = Database(binding)
    from neocortex.db.repos.business_sources import BusinessSourcesRepo

    businesses = BusinessesRepo(db)
    created = await businesses.create(name="D1 Biz", website_url="https://d1.example")
    assert (await businesses.get(created["id"]))["name"] == "D1 Biz"
    await BusinessSourcesRepo(db).upsert(
        business_id=created["id"], provider="google_places", provider_record_id="p1"
    )
    listed = await BusinessSourcesRepo(db).list_for_business(created["id"])
    assert listed[0]["provider_record_id"] == "p1"
    await BusinessResearchRepo(db).upsert(created["id"], research_status="completed")
    assert (await BusinessResearchRepo(db).get_by_business_id(created["id"]))[
        "research_status"
    ] == "completed"
    await BusinessEnrichmentRepo(db).upsert(created["id"], enrich_status="completed")
    await LeadScoresRepo(db).upsert(
        created["id"],
        overall_score=70,
        fit_score=70,
        need_score=70,
        timing_score=70,
        contactability_score=70,
        service_fit_score=70,
        confidence_score=70,
    )
    pains = PainPointsRepo(db)
    await pains.insert_many(created["id"], [{"title": "No form"}])
    assert (await pains.list_for_business(created["id"]))[0]["title"] == "No form"
    opps = OpportunitiesRepo(db)
    await opps.insert_many(created["id"], [{"title": "Add form"}])
    other = await businesses.create(name="Other")
    await pains.insert_many(other["id"], [{"title": "Keep"}])
    await pains.delete_for_business(created["id"])
    assert (await pains.list_for_business(other["id"]))[0]["title"] == "Keep"


def _fresh_import(module: str) -> subprocess.CompletedProcess[str]:
    code = (
        _WORKERS_STUB
        + "sys.path.insert(0, sys.argv[1])\n"
        + "import importlib\n"
        + "importlib.import_module(sys.argv[2])\n"
        + "assert 'neocortex.scout.enrichment.schemas' in sys.modules\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code, str(_SRC), module],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_enrichment_schemas_load_with_research():
    run = _fresh_import("neocortex.scout.research")
    assert run.returncode == 0, run.stdout + run.stderr


def test_enrichment_schemas_load_with_entry():
    run = _fresh_import("entry")
    assert run.returncode == 0, run.stdout + run.stderr
