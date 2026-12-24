"""Several niches on one campaign: validation, storage, discovery, analysis."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.session import Database
from neocortex.scout.analysis import _target_customer
from neocortex.scout.discovery import (
    attach_spare_candidate,
    compact_candidate,
    run_campaign_discovery,
)
from neocortex.scout.schemas import (
    INDUSTRIES_ERROR,
    CreateCampaignBody,
    clean_industries,
)

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle

_GEO = {"country": "US", "states": ["TX"], "cities": ["Austin"]}


def _message(exc: ValidationError) -> str:
    err = exc.errors()[0]
    ctx = err.get("ctx") or {}
    if "error" in ctx:
        return str(ctx["error"])
    return str(err.get("msg") or "").removeprefix("Value error, ")


class _FakeRequest:
    def __init__(self, body: Any = None, headers: dict | None = None) -> None:
        self._body = body
        self.headers = headers or {}
        self.url = ""

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class _FakeEnv:
    def __init__(self, conn=None) -> None:
        self.DB = FakeRawD1Binding(conn)
        self.AGENT_API_TOKEN = "test-agent-token"


def _auth(env: _FakeEnv) -> dict[str, str]:
    return {"authorization": f"Bearer {env.AGENT_API_TOKEN}"}


def _create_body(**extra: Any) -> dict[str, Any]:
    body = {"name": "Clinics", "geography": _GEO}
    body.update(extra)
    return body


def _biz(n: int, industry: str, **extra: Any) -> dict[str, Any]:
    return {
        "provider": "google_places",
        "provider_record_id": extra.pop("provider_record_id", f"mock_places_{industry}-{n}"),
        "name": extra.pop("name", f"{industry} Co {n}"),
        "address": extra.pop("address", f"{n} {industry} St"),
        "city": "Austin",
        "state": "TX",
        "country": "US",
        "postal_code": "",
        "latitude": 0,
        "longitude": 0,
        "phone": extra.pop(
            "phone",
            f"512{sum(ord(ch) for ch in industry) % 1000:03d}{n:04d}",
        ),
        "website_url": extra.pop("website_url", f"https://{industry}{n}.example"),
        "domain": extra.pop("domain", f"{industry}{n}.example"),
        "industry": extra.pop("industry", industry),
        "business_status": "OPERATIONAL",
        "google_maps_uri": "",
        "rating": 4,
        "review_count": 10,
        "photo_count": 1,
        "raw_reference": extra.pop("raw_reference", f"{industry}-{n}"),
        **extra,
    }


class _NicheSource:
    name = "google_places"

    def __init__(self, by_industry: dict[str, Any], error_for: set[str] | None = None):
        self.by_industry = by_industry
        self.error_for = error_for or set()
        self.calls: list[dict[str, Any]] = []

    async def search_businesses(self, *, industry: str, geography: dict, max_results: int):
        self.calls.append(
            {
                "industry": industry,
                "max_results": max_results,
                "cities": list(geography.get("cities") or []),
            }
        )
        if industry in self.error_for:
            raise RuntimeError(f"{industry} down")
        rows = self.by_industry.get(industry, [])
        if callable(rows):
            rows = rows(max_results)
        return list(rows)[: max_results * 2]


class _NamedSource:
    def __init__(self, name: str, items=(), error=None):
        self.name = name
        self.items = list(items)
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def search_businesses(self, *, industry: str, geography: dict, max_results: int):
        self.calls.append({"industry": industry, "max_results": max_results})
        if self.error:
            raise self.error
        return list(self.items)[: max_results * 2]


# --- validation -------------------------------------------------------------


def test_clean_industries_trims_collapses_and_drops_repeats():
    assert clean_industries(["  Dentist ", "Med  spa", "dentist"]) == ["Dentist", "Med spa"]
    assert clean_industries([]) is None
    assert clean_industries(["only"]) == ["only"]
    assert clean_industries(["a", "b", "c", "d", "e"]) == ["a", "b", "c", "d", "e"]
    assert clean_industries(["a", "b", "c", "d", "e", "f"]) is None
    assert clean_industries("Dentist") is None
    assert clean_industries(["x" * 121]) is None
    assert clean_industries(["  "]) is None


@pytest.mark.parametrize(
    "industries",
    [[], ["a", "b", "c", "d", "e", "f"], "Dentist", ["x" * 121], [1], ["ok", ""]],
)
def test_create_campaign_rejects_bad_industries(industries):
    with pytest.raises(ValidationError) as caught:
        CreateCampaignBody.model_validate(_create_body(industries=industries))
    assert _message(caught.value) == INDUSTRIES_ERROR


def test_create_campaign_accepts_one_and_five_industries():
    one = CreateCampaignBody.model_validate(_create_body(industries=["  Dentist "]))
    assert one.industries_parsed == ["Dentist"]
    five = CreateCampaignBody.model_validate(
        _create_body(industries=["a", "b", "c", "d", "e"])
    )
    assert five.industries_parsed == ["a", "b", "c", "d", "e"]


def test_create_campaign_repeats_count_after_cleaning():
    body = CreateCampaignBody.model_validate(
        _create_body(industries=["Dentist", "dentist", "DENTIST"])
    )
    assert body.industries_parsed == ["Dentist"]


def test_create_campaign_industries_win_over_industry():
    body = CreateCampaignBody.model_validate(
        _create_body(industry="plumbing", industries=["Dentist", "Med spa"])
    )
    assert body.industries_parsed == ["Dentist", "Med spa"]


def test_old_industry_string_still_required_when_industries_omitted():
    with pytest.raises(ValidationError) as caught:
        CreateCampaignBody.model_validate(_create_body())
    assert _message(caught.value) == "industry required (1-120 chars)"


# --- HTTP + storage ---------------------------------------------------------


@pytest.mark.asyncio
async def test_create_one_industry_stores_as_today_and_returns_list():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(body=_create_body(industry="plumbing"), headers=_auth(env)),
        env,
        "/api/campaigns",
        "POST",
    )
    assert response.status == 201
    campaign = json.loads(response.body)["campaign"]
    assert campaign["industry"] == "plumbing"
    assert campaign["industries"] == ["plumbing"]
    assert "industries" not in campaign["filters"]

    row = env.DB._conn.execute(
        "SELECT industry, filters_json FROM campaigns WHERE id = ?",
        (campaign["id"],),
    ).fetchone()
    assert row["industry"] == "plumbing"
    assert "industries" not in json.loads(row["filters_json"])


@pytest.mark.asyncio
async def test_create_several_industries_stores_list_in_filters():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(
            body=_create_body(industries=["Dentist", "Med spa"]),
            headers=_auth(env),
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    assert response.status == 201
    campaign = json.loads(response.body)["campaign"]
    assert campaign["industries"] == ["Dentist", "Med spa"]
    assert campaign["industry"] == "Dentist, Med spa"
    assert "industries" not in campaign["filters"]

    row = env.DB._conn.execute(
        "SELECT industry, filters_json FROM campaigns WHERE id = ?",
        (campaign["id"],),
    ).fetchone()
    stored = json.loads(row["filters_json"])
    assert row["industry"] == "Dentist, Med spa"
    assert stored["industries"] == ["Dentist", "Med spa"]


@pytest.mark.asyncio
async def test_filters_industries_from_client_are_ignored():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(
            body=_create_body(
                industry="plumbing",
                filters={"max_results": 10, "industries": ["Hacked", "Nope"]},
            ),
            headers=_auth(env),
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    campaign = json.loads(response.body)["campaign"]
    assert campaign["industries"] == ["plumbing"]
    assert "industries" not in campaign["filters"]
    row = env.DB._conn.execute(
        "SELECT filters_json FROM campaigns WHERE id = ?", (campaign["id"],)
    ).fetchone()
    assert "industries" not in json.loads(row["filters_json"])


@pytest.mark.asyncio
async def test_bad_industries_are_400_in_route_shape():
    env = _FakeEnv()
    response = await handle(
        _FakeRequest(body=_create_body(industries=[]), headers=_auth(env)),
        env,
        "/api/campaigns",
        "POST",
    )
    assert response.status == 400
    assert json.loads(response.body) == {"ok": False, "error": INDUSTRIES_ERROR}


@pytest.mark.asyncio
async def test_old_campaign_row_maps_to_industries_list():
    conn = _new_sqlite_conn()
    now = "2026-01-01T00:00:00+00:00"
    conn.execute(
        "INSERT INTO campaigns (id, name, industry, geography_json, filters_json, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("camp_old", "Old", "plumbing", "{}", "{}", now, now),
    )
    conn.execute(
        "INSERT INTO campaigns (id, name, industry, geography_json, filters_json, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("camp_empty", "Empty", "", "{}", "{}", now, now),
    )
    conn.commit()
    repo = CampaignsRepo(FakeD1(conn))
    old = await repo.get("camp_old")
    empty = await repo.get("camp_empty")
    assert old["industries"] == ["plumbing"]
    assert old["industry"] == "plumbing"
    assert empty["industries"] == []
    assert empty["industry"] == ""


@pytest.mark.asyncio
async def test_get_and_list_include_industries():
    env = _FakeEnv()
    created = await handle(
        _FakeRequest(
            body=_create_body(industries=["Dentist", "Med spa"]),
            headers=_auth(env),
        ),
        env,
        "/api/campaigns",
        "POST",
    )
    campaign_id = json.loads(created.body)["campaign"]["id"]
    listed = json.loads(
        (await handle(_FakeRequest(headers=_auth(env)), env, "/api/campaigns", "GET")).body
    )
    fetched = json.loads(
        (
            await handle(
                _FakeRequest(headers=_auth(env)),
                env,
                f"/api/campaigns/{campaign_id}",
                "GET",
            )
        ).body
    )
    assert listed["campaigns"][0]["industries"] == ["Dentist", "Med spa"]
    assert fetched["campaign"]["industry"] == "Dentist, Med spa"
    assert "industries" not in fetched["campaign"]["filters"]


# --- from-icp ---------------------------------------------------------------


def _icp_conn():
    import importlib.util

    path = Path(__file__).resolve().parent / "test_icp_import.py"
    spec = importlib.util.spec_from_file_location("test_icp_import_helpers", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    conn_env = mod._FakeEnv()
    mod._seed_icp(conn_env._conn)
    return conn_env


@pytest.mark.asyncio
async def test_from_icp_without_industry_keeps_first_default():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(body={"icp_id": "icp_approved_1"}, headers=_auth(env)),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    campaign = json.loads(resp.body)["campaign"]
    assert campaign["industry"] == "hvac"
    assert campaign["industries"] == ["hvac"]
    assert campaign["name"] == "Texas HVAC ICP — hvac"


@pytest.mark.asyncio
async def test_from_icp_several_industries_join_default_name():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(
            body={"icp_id": "icp_approved_1", "industries": ["Dentist", "Med spa"]},
            headers=_auth(env),
        ),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 201
    campaign = json.loads(resp.body)["campaign"]
    assert campaign["industries"] == ["Dentist", "Med spa"]
    assert campaign["industry"] == "Dentist, Med spa"
    assert campaign["name"] == "Texas HVAC ICP — Dentist, Med spa"


@pytest.mark.asyncio
async def test_from_icp_bad_industries_are_400():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(
            body={
                "icp_id": "icp_approved_1",
                "industries": ["a", "b", "c", "d", "e", "f"],
            },
            headers=_auth(env),
        ),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 400
    assert json.loads(resp.body) == {"ok": False, "error": INDUSTRIES_ERROR}


@pytest.mark.asyncio
async def test_from_icp_null_industries_are_400():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(
            body={"icp_id": "icp_approved_1", "industry": "plumbing", "industries": None},
            headers=_auth(env),
        ),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 400
    assert json.loads(resp.body) == {"ok": False, "error": INDUSTRIES_ERROR}


@pytest.mark.asyncio
async def test_from_icp_omitted_industries_still_works():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(body={"icp_id": "icp_approved_1"}, headers=_auth(env)),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    assert resp.status == 201
    assert json.loads(resp.body)["campaign"]["industry"] == "hvac"


@pytest.mark.asyncio
async def test_from_icp_industries_win_over_industry():
    env = _icp_conn()
    resp = await handle(
        _FakeRequest(
            body={
                "icp_id": "icp_approved_1",
                "industry": "plumbing",
                "industries": ["Dentist"],
            },
            headers=_auth(env),
        ),
        env,
        "/api/campaigns/from-icp",
        "POST",
    )
    campaign = json.loads(resp.body)["campaign"]
    assert campaign["industries"] == ["Dentist"]
    assert campaign["industry"] == "Dentist"


# --- discovery --------------------------------------------------------------


async def _seed_multi(
    conn, niches: list[str], max_results: int, geography: dict | None = None
) -> dict[str, Any]:
    industry = ", ".join(niches) if len(niches) > 1 else niches[0]
    filters: dict[str, Any] = {"max_results": max_results}
    if len(niches) > 1:
        filters["industries"] = niches
    return await CampaignsRepo(FakeD1(conn)).create(
        name="Niches",
        industry=industry,
        geography=geography or _GEO,
        filters=filters,
    )


@pytest.mark.asyncio
async def test_one_niche_keeps_single_find_and_call_count(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist"], 4)
    source = _NicheSource({"Dentist": [_biz(i, "Dentist") for i in range(1, 5)]})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)

    assert [(c["industry"], c["max_results"]) for c in source.calls] == [("Dentist", 4)]


@pytest.mark.asyncio
async def test_several_niches_share_max_results_and_interleave(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 4)
    source = _NicheSource(
        {
            "Dentist": [_biz(i, "Dentist") for i in range(1, 5)],
            "Med spa": [_biz(i, "Med spa") for i in range(1, 5)],
        }
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    result = await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)

    assert [c["industry"] for c in source.calls] == ["Dentist", "Med spa"]
    assert [c["max_results"] for c in source.calls] == [2, 2]
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    businesses = BusinessesRepo(Database(env.DB))
    niches = []
    for lead in leads:
        biz = await businesses.get(lead["business_id"])
        niches.append(biz["industry"])
    assert len(niches) == 4
    assert niches.count("Dentist") == 2
    assert niches.count("Med spa") == 2
    spare_niches = [row["industry"] for row in result["spare_candidates"]]
    assert spare_niches == ["Dentist", "Med spa", "Dentist", "Med spa"]
    assert "Dentist, Med spa" not in niches
    assert "Dentist, Med spa" not in spare_niches


@pytest.mark.asyncio
async def test_max_results_below_niche_count_searches_first_niches_only(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa", "HVAC"], 2)
    source = _NicheSource(
        {
            "Dentist": [_biz(1, "Dentist")],
            "Med spa": [_biz(1, "Med spa")],
            "HVAC": [_biz(1, "HVAC")],
        }
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["industry"] for c in source.calls] == ["Dentist", "Med spa"]


@pytest.mark.asyncio
async def test_duplicate_across_niches_keeps_first_niche(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 2)
    shared = dict(
        phone="5125550199",
        provider_record_id="mock_places_same-place",
        domain="same.example",
    )
    source = _NicheSource(
        {
            "Dentist": [_biz(1, "Dentist", **shared), _biz(2, "Dentist")],
            "Med spa": [_biz(1, "Med spa", **shared), _biz(2, "Med spa")],
        }
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    items = (await BusinessesRepo(Database(env.DB)).list())["items"]
    assert len(items) == 2
    by_name = {row["name"]: row["industry"] for row in items}
    assert by_name["Dentist Co 1"] == "Dentist"
    assert "Med spa Co 1" not in by_name


@pytest.mark.asyncio
async def test_one_niche_failing_does_not_stop_the_other(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 2)
    source = _NicheSource(
        {"Med spa": [_biz(1, "Med spa"), _biz(2, "Med spa")]},
        error_for={"Dentist"},
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    result = await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["max_results"] for c in source.calls] == [1, 2]
    assert result["created"] == 2
    items = (await BusinessesRepo(Database(env.DB)).list())["items"]
    assert {row["industry"] for row in items} == {"Med spa"}


@pytest.mark.asyncio
async def test_all_niches_failing_raises(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 2)
    source = _NicheSource({}, error_for={"Dentist", "Med spa"})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    with pytest.raises(RuntimeError, match="No business source could answer"):
        await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)


@pytest.mark.asyncio
async def test_missing_provider_industry_uses_searched_niche(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 2)
    bare = _biz(1, "Dentist")
    bare["industry"] = ""
    source = _NicheSource({"Dentist": [bare], "Med spa": [_biz(1, "Med spa")]})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    items = (await BusinessesRepo(Database(env.DB)).list())["items"]
    industries = sorted(row["industry"] for row in items)
    assert industries == ["Dentist", "Med spa"]


@pytest.mark.asyncio
async def test_spare_attach_keeps_candidate_niche_not_joined_text():
    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 2)
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()
    spare = compact_candidate(_biz(9, "Med spa"))
    assert spare["industry"] == "Med spa"
    attached = await attach_spare_candidate(env, campaign["id"], spare)
    biz = await BusinessesRepo(Database(env.DB)).get(attached["business_id"])
    assert biz["industry"] == "Med spa"

    bare = compact_candidate(_biz(8, "Dentist"))
    bare["industry"] = ""
    attached_bare = await attach_spare_candidate(env, campaign["id"], bare)
    stored = await BusinessesRepo(Database(env.DB)).get(attached_bare["business_id"])
    assert stored["industry"] == "Dentist"


@pytest.mark.asyncio
async def test_twenty_leads_over_three_niches_ask_seven_seven_six(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    niches = ["Dentist", "Med spa", "HVAC"]
    campaign = await _seed_multi(conn, niches, 20)
    source = _NicheSource({name: [_biz(i, name) for i in range(1, 21)] for name in niches})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["max_results"] for c in source.calls] == [7, 7, 6]
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    assert len(leads) == 20


@pytest.mark.asyncio
async def test_three_leads_over_five_niches_stop_when_filled(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    niches = ["Dentist", "Med spa", "HVAC", "Plumber", "Bakery"]
    campaign = await _seed_multi(conn, niches, 3)
    source = _NicheSource({name: [_biz(1, name)] for name in niches})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["industry"] for c in source.calls] == ["Dentist", "Med spa", "HVAC"]
    assert [c["max_results"] for c in source.calls] == [1, 1, 1]


@pytest.mark.asyncio
async def test_three_leads_over_five_niches_continue_when_early_niches_empty(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    niches = ["Dentist", "Med spa", "HVAC", "Plumber", "Bakery"]
    campaign = await _seed_multi(conn, niches, 3)
    source = _NicheSource(
        {
            "Plumber": [_biz(1, "Plumber"), _biz(2, "Plumber")],
            "Bakery": [_biz(1, "Bakery"), _biz(2, "Bakery")],
        }
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["industry"] for c in source.calls] == niches
    items = (await BusinessesRepo(Database(env.DB)).list())["items"]
    assert len(items) == 3
    assert {row["industry"] for row in items} <= {"Plumber", "Bakery"}


@pytest.mark.asyncio
async def test_empty_niche_carries_shortage_to_the_next(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 10)
    source = _NicheSource({"Med spa": [_biz(i, "Med spa") for i in range(1, 21)]})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["max_results"] for c in source.calls] == [5, 10]
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    assert len(leads) == 10


@pytest.mark.asyncio
async def test_top_up_only_niches_that_filled_their_share(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    niches = ["Dentist", "Med spa", "HVAC"]
    campaign = await _seed_multi(conn, niches, 10)
    source = _NicheSource({"Dentist": [_biz(i, "Dentist") for i in range(1, 13)]})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [(c["industry"], c["max_results"]) for c in source.calls] == [
        ("Dentist", 4),
        ("Med spa", 3),
        ("HVAC", 6),
        ("Dentist", 6),
    ]
    leads = await CampaignLeadsRepo(Database(env.DB)).list_for_campaign(campaign["id"])
    assert len(leads) == 10


@pytest.mark.asyncio
async def test_no_top_up_when_lead_count_is_met(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 4)
    source = _NicheSource(
        {
            "Dentist": [_biz(i, "Dentist") for i in range(1, 9)],
            "Med spa": [_biz(i, "Med spa") for i in range(1, 9)],
        }
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert len(source.calls) == 2


@pytest.mark.asyncio
async def test_niches_rotate_cities_when_share_is_smaller(monkeypatch):
    import neocortex.scout.discovery as discovery

    cities = [f"City{i}" for i in range(10)]
    geography = {"country": "US", "states": ["TX"], "cities": cities}
    niches = ["Dentist", "Med spa", "HVAC", "Plumber", "Bakery"]
    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, niches, 40, geography=geography)
    source = _NicheSource({name: [_biz(i, name) for i in range(1, 17)] for name in niches})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert [c["max_results"] for c in source.calls] == [8, 8, 8, 8, 8]
    asked_cities = [c["cities"][:8] for c in source.calls]
    assert asked_cities[0] == cities[:8]
    assert asked_cities[1][0] == "City8"
    covered = {city for group in asked_cities for city in group}
    assert covered == set(cities)
    stored = await CampaignsRepo(FakeD1(conn)).get(campaign["id"])
    assert stored["geography"]["cities"] == cities


@pytest.mark.asyncio
async def test_one_niche_still_searches_every_city_in_one_call(monkeypatch):
    import neocortex.scout.discovery as discovery

    cities = [f"City{i}" for i in range(10)]
    geography = {"country": "US", "states": ["TX"], "cities": cities}
    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist"], 40, geography=geography)
    source = _NicheSource({"Dentist": [_biz(i, "Dentist") for i in range(1, 5)]})
    monkeypatch.setattr(discovery, "_sources", lambda _env: [source])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert len(source.calls) == 1
    assert source.calls[0]["max_results"] == 40
    assert source.calls[0]["cities"] == cities


@pytest.mark.asyncio
async def test_apify_runs_for_at_most_one_niche(monkeypatch):
    import neocortex.scout.discovery as discovery

    conn = _new_sqlite_conn()
    campaign = await _seed_multi(conn, ["Dentist", "Med spa"], 4)
    google = _NamedSource("google_places", error=RuntimeError("google down"))
    apify = _NamedSource(
        "apify",
        [_biz(i, "Dentist") for i in range(1, 5)] + [_biz(i, "Med spa") for i in range(1, 5)],
    )
    monkeypatch.setattr(discovery, "_sources", lambda _env: [google, apify])
    env = type("E", (), {"DB": FakeRawD1Binding(conn)})()

    await run_campaign_discovery(env, campaign["id"], job_id="j", research=False)
    assert len(google.calls) == 2
    assert len(apify.calls) == 1
    assert apify.calls[0]["industry"] == "Dentist"


# --- analysis ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_analysis_one_niche_wording_unchanged():
    conn = _new_sqlite_conn()
    db = Database(FakeRawD1Binding(conn))
    campaign = await CampaignsRepo(db).create(
        name="One", industry="Dentist", geography=_GEO, filters={}
    )
    biz = await BusinessesRepo(db).create(name="Acme Dental", industry="Dentist")
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    target = await _target_customer(db, biz["id"])
    assert target["campaign_industry"] == "Dentist"


@pytest.mark.asyncio
async def test_analysis_several_niches_read_as_alternatives():
    conn = _new_sqlite_conn()
    db = Database(FakeRawD1Binding(conn))
    campaign = await CampaignsRepo(db).create(
        name="Two",
        industry="Dentist, Med spa",
        geography=_GEO,
        filters={"industries": ["Dentist", "Med spa"]},
    )
    biz = await BusinessesRepo(db).create(name="Acme Dental", industry="Dentist")
    await CampaignLeadsRepo(db).attach(campaign_id=campaign["id"], business_id=biz["id"])
    target = await _target_customer(db, biz["id"])
    assert target["campaign_industry"] == "Dentist or Med spa"
