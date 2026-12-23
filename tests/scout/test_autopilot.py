"""Tests for `neocortex.scout.autopilot.run_autopilot`.

Uses `FakeRawD1Binding` as `env.DB`. Discovery / enrichment / dossier are
monkeypatched (or installed as contract fakes in `sys.modules`) so this
file stays offline and does not depend on parallel-owned modules landing.
`0004_scout_ai.sql` is applied on the test connection so `lead_scores`
exists for the scored-lead query.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.scout.autopilot import run_autopilot

_ROOT = Path(__file__).resolve().parents[2]
_SCOUT_AI_MIGRATION = _ROOT / "infra" / "migrations" / "0004_scout_ai.sql"


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)


def _conn_with_scout_ai():
    conn = _new_sqlite_conn()
    conn.executescript(_SCOUT_AI_MIGRATION.read_text())
    conn.commit()
    return conn


@pytest.fixture(autouse=True)
def _restore_real_modules():
    """The contract fakes replace entries in `sys.modules`; put the real ones
    back so later test files don't silently run against the fakes."""
    names = ("neocortex.scout.enrichment_service", "neocortex.scout.dossier")
    saved = {name: sys.modules.get(name) for name in names}
    yield
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


def _install_contract_fakes(
    *,
    enrich_calls: list[str],
    dossier_calls: list[str],
    dossier_skipped: set[str] | None = None,
) -> None:
    """Install contract modules so autopilot's lazy imports resolve."""
    dossier_skipped = dossier_skipped or set()

    enrich_mod = types.ModuleType("neocortex.scout.enrichment_service")

    async def run_business_enrichment(env: Any, business_id: str, *args: Any, **kwargs: Any) -> dict:
        enrich_calls.append(business_id)
        return {"ok": True, "business_id": business_id}

    enrich_mod.run_business_enrichment = run_business_enrichment  # type: ignore[attr-defined]
    sys.modules["neocortex.scout.enrichment_service"] = enrich_mod

    dossier_mod = types.ModuleType("neocortex.scout.dossier")

    async def run_generate_dossier(env: Any, business_id: str, *args: Any, **kwargs: Any) -> dict:
        dossier_calls.append(business_id)
        if business_id in dossier_skipped:
            return {"skipped": True, "business_id": business_id}
        return {"skipped": False, "business_id": business_id}

    dossier_mod.run_generate_dossier = run_generate_dossier  # type: ignore[attr-defined]
    sys.modules["neocortex.scout.dossier"] = dossier_mod


@pytest.mark.asyncio
async def test_list_autopilot_campaigns_filters_enabled_active_or_draft():
    repo = CampaignsRepo(FakeD1())
    enabled_draft = await repo.create(
        name="Autopilot Draft",
        industry="plumbing",
        geography={"country": "US"},
        filters={"max_results": 10},
        autopilot_enabled=True,
        autopilot_target_leads=5,
        autopilot_min_score=0.6,
    )
    enabled_active = await repo.create(
        name="Autopilot Active",
        industry="hvac",
        geography={"country": "US"},
        filters={},
        autopilot_enabled=True,
    )
    await repo.update_status(enabled_active["id"], "active")
    await repo.create(
        name="Disabled",
        industry="x",
        geography={"country": "US"},
        filters={},
        autopilot_enabled=False,
    )
    paused = await repo.create(
        name="Paused Autopilot",
        industry="x",
        geography={"country": "US"},
        filters={},
        autopilot_enabled=True,
    )
    await repo.update_status(paused["id"], "paused")

    listed = await repo.list_autopilot_campaigns()
    ids = {c["id"] for c in listed}
    assert enabled_draft["id"] in ids
    assert enabled_active["id"] in ids
    assert paused["id"] not in ids
    assert all(c["autopilot_enabled"] for c in listed)


@pytest.mark.asyncio
async def test_run_autopilot_enqueues_discovery_and_counts_enrich_dossier(monkeypatch):
    conn = _conn_with_scout_ai()
    env = _FakeEnv(conn)
    db = FakeD1(conn)
    campaigns = CampaignsRepo(db)

    campaign = await campaigns.create(
        name="Target Campaign",
        industry="plumbing",
        geography={"country": "US", "states": ["TX"], "cities": []},
        filters={"max_results": 10},
        autopilot_enabled=True,
        autopilot_target_leads=5,
        autopilot_min_score=0.55,
    )
    await campaigns.update_status(campaign["id"], "active")

    # One existing lead below target → discovery should run for needed=4.
    now = "2026-01-01T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at)
        VALUES ('biz_existing', 'Existing', 'https://existing.example.com', 'qualified', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO campaign_leads (id, campaign_id, business_id, added_at)
        VALUES ('cl_existing', ?, 'biz_existing', ?)
        """,
        (campaign["id"], now),
    )
    conn.execute(
        """
        INSERT INTO lead_scores (
            id, business_id, overall_score, fit_score, need_score, timing_score,
            contactability_score, service_fit_score, confidence_score,
            explanation_json, model_version, scored_at
        ) VALUES ('ls_existing', 'biz_existing', 80, 0, 0, 0, 0, 0, 0, '[]', '', ?)
        """,
        (now,),
    )
    # Below-threshold scored lead — must not enrich/dossier.
    conn.execute(
        """
        INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at)
        VALUES ('biz_low', 'Low', 'https://low.example.com', 'qualified', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO campaign_leads (id, campaign_id, business_id, added_at)
        VALUES ('cl_low', ?, 'biz_low', ?)
        """,
        (campaign["id"], now),
    )
    conn.execute(
        """
        INSERT INTO lead_scores (
            id, business_id, overall_score, fit_score, need_score, timing_score,
            contactability_score, service_fit_score, confidence_score,
            explanation_json, model_version, scored_at
        ) VALUES ('ls_low', 'biz_low', 10, 0, 0, 0, 0, 0, 0, '[]', '', ?)
        """,
        (now,),
    )
    conn.commit()

    discovery_calls: list[tuple[str, str, int]] = []

    async def fake_discovery(
        env: Any, campaign_id: str, job_id: str, max_results_override: int = 0
    ) -> dict:
        discovery_calls.append((campaign_id, job_id, max_results_override))
        return {
            "discovered": 0,
            "created": 0,
            "linked_existing": 0,
            "skipped_duplicates_in_batch": 0,
        }

    monkeypatch.setattr(
        "neocortex.scout.discovery.run_campaign_discovery", fake_discovery
    )

    enrich_calls: list[str] = []
    dossier_calls: list[str] = []
    _install_contract_fakes(enrich_calls=enrich_calls, dossier_calls=dossier_calls)

    report = await run_autopilot(env)

    assert "ran_at" in report
    assert len(report["campaigns"]) == 1
    entry = report["campaigns"][0]
    assert entry["campaign_id"] == campaign["id"]
    assert entry["name"] == "Target Campaign"
    assert entry["lead_count"] == 2  # existing + low
    assert entry["target"] == 5
    assert entry["discovery_enqueued"] is True
    assert entry["enriched"] == 1
    assert entry["dossiers"] == 1

    assert len(discovery_calls) == 1
    assert discovery_calls[0][0] == campaign["id"]
    assert discovery_calls[0][2] == 3  # target 5 - lead_count 2
    assert enrich_calls == ["biz_existing"]
    assert dossier_calls == ["biz_existing"]


@pytest.mark.asyncio
async def test_run_autopilot_skips_dossier_when_skipped_flag(monkeypatch):
    conn = _conn_with_scout_ai()
    env = _FakeEnv(conn)
    db = FakeD1(conn)
    campaigns = CampaignsRepo(db)

    campaign = await campaigns.create(
        name="Full",
        industry="x",
        geography={"country": "US"},
        filters={"max_results": 40},
        autopilot_enabled=True,
        autopilot_target_leads=1,  # already at/above target with 1 lead
        autopilot_min_score=0.5,
    )
    await campaigns.update_status(campaign["id"], "draft")

    now = "2026-01-01T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at)
        VALUES ('biz_a', 'A', 'https://a.example.com', 'contact_found', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO campaign_leads (id, campaign_id, business_id, added_at)
        VALUES ('cl_a', ?, 'biz_a', ?)
        """,
        (campaign["id"], now),
    )
    conn.execute(
        """
        INSERT INTO lead_scores (
            id, business_id, overall_score, fit_score, need_score, timing_score,
            contactability_score, service_fit_score, confidence_score,
            explanation_json, model_version, scored_at
        ) VALUES ('ls_a', 'biz_a', 90, 0, 0, 0, 0, 0, 0, '[]', '', ?)
        """,
        (now,),
    )
    conn.commit()

    async def fake_discovery(*args: Any, **kwargs: Any) -> dict:
        raise AssertionError("discovery should not run when lead_count >= target")

    monkeypatch.setattr(
        "neocortex.scout.discovery.run_campaign_discovery", fake_discovery
    )

    enrich_calls: list[str] = []
    dossier_calls: list[str] = []
    _install_contract_fakes(
        enrich_calls=enrich_calls,
        dossier_calls=dossier_calls,
        dossier_skipped={"biz_a"},
    )

    report = await run_autopilot(env)
    entry = report["campaigns"][0]
    assert entry["discovery_enqueued"] is False
    assert entry["enriched"] == 1
    assert entry["dossiers"] == 0
    assert dossier_calls == ["biz_a"]


@pytest.mark.asyncio
async def test_run_autopilot_degrades_when_enrichment_and_discovery_fail(monkeypatch):
    conn = _conn_with_scout_ai()
    env = _FakeEnv(conn)
    db = FakeD1(conn)
    campaigns = CampaignsRepo(db)

    campaign = await campaigns.create(
        name="Degraded",
        industry="x",
        geography={"country": "US"},
        filters={"max_results": 5},
        autopilot_enabled=True,
        autopilot_target_leads=10,
        autopilot_min_score=0.5,
    )

    now = "2026-01-01T00:00:00+00:00"
    conn.execute(
        """
        INSERT INTO businesses (id, name, website_url, lifecycle_status, created_at, updated_at)
        VALUES ('biz_b', 'B', 'https://b.example.com', 'analyzing', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO campaign_leads (id, campaign_id, business_id, added_at)
        VALUES ('cl_b', ?, 'biz_b', ?)
        """,
        (campaign["id"], now),
    )
    conn.execute(
        """
        INSERT INTO lead_scores (
            id, business_id, overall_score, fit_score, need_score, timing_score,
            contactability_score, service_fit_score, confidence_score,
            explanation_json, model_version, scored_at
        ) VALUES ('ls_b', 'biz_b', 0.7, 0, 0, 0, 0, 0, 0, '[]', '', ?)
        """,
        (now,),
    )
    conn.commit()

    async def boom_discovery(*args: Any, **kwargs: Any) -> dict:
        raise RuntimeError("discovery down")

    monkeypatch.setattr(
        "neocortex.scout.discovery.run_campaign_discovery", boom_discovery
    )

    enrich_mod = types.ModuleType("neocortex.scout.enrichment_service")

    async def boom_enrich(*args: Any, **kwargs: Any) -> dict:
        raise RuntimeError("enrich down")

    enrich_mod.run_business_enrichment = boom_enrich  # type: ignore[attr-defined]
    sys.modules["neocortex.scout.enrichment_service"] = enrich_mod

    # Dossier module missing entirely → ImportError swallowed.
    sys.modules.pop("neocortex.scout.dossier", None)

    report = await run_autopilot(env)
    entry = report["campaigns"][0]
    assert entry["discovery_enqueued"] is False
    assert entry["enriched"] == 0
    assert entry["dossiers"] == 0


@pytest.mark.asyncio
async def test_run_autopilot_empty_when_no_autopilot_campaigns():
    env = _FakeEnv(_conn_with_scout_ai())
    report = await run_autopilot(env)
    assert report["campaigns"] == []
    assert isinstance(report["ran_at"], str)


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_autopilot_closes_its_discovery_job(monkeypatch, fails):
    """An open row would block every later discovery of the campaign."""
    conn = _conn_with_scout_ai()
    campaigns = CampaignsRepo(FakeD1(conn))
    await campaigns.create(
        name="A",
        industry="x",
        geography={"country": "US"},
        filters={},
        autopilot_enabled=True,
    )

    async def discovery(*_args):
        if fails:
            raise RuntimeError("Places down")
        return {}

    monkeypatch.setattr("neocortex.scout.discovery.run_campaign_discovery", discovery)
    await run_autopilot(_FakeEnv(conn))
    row = conn.execute("SELECT status, error FROM jobs").fetchone()
    assert tuple(row) == (("failed", "Places down") if fails else ("completed", ""))
