"""Location handling: country helpers, campaign geography validation,
Places query building, ICP country normalisation and business facets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, FakeRawD1Binding, _new_sqlite_conn
from neocortex.auth.password import hash_password
from neocortex.auth.sessions import new_expiry
from neocortex.db.session import Database
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.campaign_leads import CampaignLeadsRepo
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.scout import geo
from neocortex.scout.icp_import import _geography_from_icp
from neocortex.scout.providers import google_places
from neocortex.scout.providers.google_places import (
    GooglePlacesProvider,
    _build_text_query,
    _city_pairs,
)
import sys

from neocortex.scout.schemas import validate_geography as _validate_geography

_API_TESTS = Path(__file__).resolve().parents[1] / "api"
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

from support import call as handle


# --- geo helpers -------------------------------------------------------------


def test_to_iso2_accepts_codes_and_names():
    assert geo.to_iso2("bd") == "BD"
    assert geo.to_iso2("Bangladesh") == "BD"
    assert geo.to_iso2(" united states ") == "US"
    assert geo.to_iso2("USA") == "US"
    assert geo.to_iso2("Atlantis") is None
    assert geo.to_iso2("") is None
    assert geo.to_iso2(None) is None


def test_country_name_maps_codes_and_passes_names_through():
    assert geo.country_name("BD") == "Bangladesh"
    assert geo.country_name("us") == "United States"
    assert geo.country_name("Bangladesh") == "Bangladesh"
    assert geo.country_name("") == ""


# --- campaign geography validation --------------------------------------------


def test_validate_geography_normalises_country_case():
    geography, err = _validate_geography({"country": "bd", "states": ["Dhaka Division"]})
    assert err == ""
    assert geography == {"country": "BD", "states": ["Dhaka Division"], "cities": []}


@pytest.mark.parametrize("country", ["Bangladesh", "XX", "USA", "13"])
def test_validate_geography_rejects_unknown_country(country):
    geography, err = _validate_geography({"country": country})
    assert geography is None
    assert "ISO" in err


def test_validate_geography_caps_cities():
    cities = [f"Town {i}" for i in range(11)]
    geography, err = _validate_geography({"country": "US", "cities": cities})
    assert geography is None
    assert "10" in err
    ok, err = _validate_geography({"country": "US", "cities": cities[:10]})
    assert err == "" and len(ok["cities"]) == 10


def test_validate_geography_accepts_city_state_pairs_and_mapping():
    geography, err = _validate_geography(
        {
            "country": "US",
            "states": ["Texas", "Oklahoma"],
            "cities": [{"city": "Austin", "state": "Texas"}, "Tulsa", "Smallville"],
            "city_states": {"Tulsa": "Oklahoma"},
        }
    )
    assert err == ""
    assert geography["cities"] == ["Austin", "Tulsa", "Smallville"]
    assert geography["city_states"] == {"Austin": "Texas", "Tulsa": "Oklahoma"}


def test_validate_geography_old_shape_unchanged():
    geography, err = _validate_geography(
        {"country": "US", "states": ["TX"], "cities": ["Austin"]}
    )
    assert err == ""
    assert geography == {"country": "US", "states": ["TX"], "cities": ["Austin"]}


def test_validate_geography_rejects_bad_city_states():
    geography, err = _validate_geography({"country": "US", "city_states": ["x"]})
    assert geography is None


# --- Places query --------------------------------------------------------------


def test_text_query_uses_country_name_and_own_state():
    geography = {
        "country": "BD",
        "states": ["Dhaka Division", "Chittagong"],
        "cities": ["Dhaka", "Chattogram"],
        "city_states": {"Dhaka": "Dhaka Division", "Chattogram": "Chittagong"},
    }
    pairs = _city_pairs(geography)
    assert pairs == [("Dhaka", "Dhaka Division"), ("Chattogram", "Chittagong")]
    queries = [_build_text_query("dentist", geography, c, s) for c, s in pairs]
    assert queries == [
        "dentist Dhaka Dhaka Division Bangladesh",
        "dentist Chattogram Chittagong Bangladesh",
    ]


def test_text_query_old_shape_single_state_and_legacy_country_name():
    geography = {"country": "Bangladesh", "states": ["Dhaka Division"], "cities": ["Dhaka"]}
    (city, state), = _city_pairs(geography)
    assert _build_text_query("dentist", geography, city, state) == (
        "dentist Dhaka Dhaka Division Bangladesh"
    )


def test_text_query_old_shape_multiple_states_not_glued_to_every_city():
    geography = {"country": "US", "states": ["TX", "OK"], "cities": ["Austin"]}
    (city, state), = _city_pairs(geography)
    assert _build_text_query("hvac", geography, city, state) == "hvac Austin United States"


def test_text_query_without_cities_lists_states():
    geography = {"country": "US", "states": ["Texas", "Oklahoma"], "cities": []}
    assert _city_pairs(geography) == []
    assert _build_text_query("hvac", geography) == "hvac Texas Oklahoma United States"


def test_city_pairs_accepts_object_cities():
    geography = {"country": "US", "cities": [{"city": "Austin", "state": "Texas"}]}
    assert _city_pairs(geography) == [("Austin", "Texas")]


class _Resp:
    status = 200

    async def json(self) -> Any:
        return {"places": []}

    async def text(self) -> str:
        return "{}"


@pytest.mark.asyncio
async def test_provider_sends_one_query_per_city(monkeypatch):
    bodies: list[dict] = []

    async def fake_fetch(url: str, **kwargs: Any) -> Any:
        bodies.append(json.loads(kwargs["body"]))
        return _Resp()

    monkeypatch.setattr(google_places, "fetch", fake_fetch)
    await GooglePlacesProvider("k").search_businesses(
        industry="dentist",
        geography={
            "country": "BD",
            "states": ["Dhaka Division", "Chittagong"],
            "cities": ["Dhaka", "Chattogram"],
            "city_states": {"Dhaka": "Dhaka Division", "Chattogram": "Chittagong"},
        },
        max_results=10,
    )
    assert [b["textQuery"] for b in bodies] == [
        "dentist Dhaka Dhaka Division Bangladesh",
        "dentist Chattogram Chittagong Bangladesh",
    ]


# --- ICP import ----------------------------------------------------------------


def test_icp_geography_normalises_country_name():
    geography = _geography_from_icp(
        {"geographies": [{"country": "Bangladesh", "state": "Dhaka Division", "city": "Dhaka"}]}
    )
    assert geography["country"] == "BD"
    assert geography["city_states"] == {"Dhaka": "Dhaka Division"}


def test_icp_geography_keeps_unknown_country_and_defaults_to_us():
    assert _geography_from_icp({"geographies": [{"country": "Narnia"}]})["country"] == "Narnia"
    assert _geography_from_icp({})["country"] == "US"


# --- routes: create + facets ---------------------------------------------------


class _FakeRequest:
    def __init__(self, url: str = "", body: Any = None, headers: dict | None = None) -> None:
        self.url = url
        self._body = body
        self.headers = headers or {}

    async def json(self) -> Any:
        if self._body is None:
            raise ValueError("no body")
        return self._body

    async def text(self) -> str:
        return json.dumps(self._body)


class _FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1Binding(_new_sqlite_conn())
        self.AGENT_API_TOKEN = "test-agent-token"
        self.DISCOVERY_WORKFLOW = None
        self.RESEARCH_WORKFLOW = None


_AGENT = {"authorization": "Bearer test-agent-token"}


@pytest.mark.asyncio
async def test_create_campaign_rejects_country_name():
    env = _FakeEnv()
    body = {"name": "X", "industry": "dentist", "geography": {"country": "Bangladesh"}}
    resp = await handle(_FakeRequest(body=body, headers=_AGENT), env, "/api/campaigns", "POST")
    assert resp.status == 400


@pytest.mark.asyncio
async def test_create_campaign_stores_iso2_and_city_states():
    env = _FakeEnv()
    body = {
        "name": "Dhaka dentists",
        "industry": "dentist",
        "geography": {
            "country": "bd",
            "states": ["Dhaka Division"],
            "cities": ["Dhaka"],
            "city_states": {"Dhaka": "Dhaka Division"},
        },
    }
    resp = await handle(_FakeRequest(body=body, headers=_AGENT), env, "/api/campaigns", "POST")
    assert resp.status == 201
    geography = json.loads(resp.body)["campaign"]["geography"]
    assert geography["country"] == "BD"
    assert geography["cities"] == ["Dhaka"]
    assert geography["city_states"] == {"Dhaka": "Dhaka Division"}


async def _seed_businesses(env: _FakeEnv) -> tuple[str, str]:
    db = FakeD1(env.DB._conn)
    biz = BusinessesRepo(db)
    camps = CampaignsRepo(db)
    leads = CampaignLeadsRepo(db)
    mine = await camps.create(
        name="A", industry="x", geography={"country": "BD"}, filters={},
        created_by_user_id="user_a",
    )
    other = await camps.create(
        name="B", industry="x", geography={"country": "US"}, filters={},
        created_by_user_id="user_b",
    )
    rows = [
        ("BD", "Dhaka Division", mine),
        ("BD", "Dhaka Division", mine),
        ("BD", "Chittagong", mine),
        ("US", "TX", other),
        ("SG", "", other),
        ("", "", other),
    ]
    for i, (country, state, camp) in enumerate(rows):
        b = await biz.create(name=f"Biz {i}", country=country, state=state)
        await leads.attach(campaign_id=camp["id"], business_id=b["id"])
    return mine["id"], other["id"]


async def _session(env: _FakeEnv, user_id: str, role: str) -> dict[str, str]:
    db = Database(env.DB)
    await UsersRepo(db).create(
        id=user_id, email=f"{user_id}@example.com", name=user_id,
        password_hash=await hash_password("x"), role=role,
    )
    token = f"sess-{user_id}"
    await SessionsRepo(db).create(user_id=user_id, token=token, expires_at=new_expiry())
    return {"cookie": f"session={token}"}


@pytest.mark.asyncio
async def test_facets_requires_auth():
    env = _FakeEnv()
    resp = await handle(_FakeRequest(), env, "/api/businesses/facets", "GET")
    assert resp.status == 401


@pytest.mark.asyncio
async def test_facets_unrestricted_returns_all_countries_and_states():
    env = _FakeEnv()
    await _seed_businesses(env)
    resp = await handle(_FakeRequest(headers=_AGENT), env, "/api/businesses/facets", "GET")
    assert resp.status == 200
    body = json.loads(resp.body)
    assert body["countries"] == [
        {"country": "BD", "count": 3},
        {"country": "SG", "count": 1},
        {"country": "US", "count": 1},
    ]
    assert body["states"]["BD"] == [
        {"state": "Dhaka Division", "count": 2},
        {"state": "Chittagong", "count": 1},
    ]
    assert body["states"]["US"] == [{"state": "TX", "count": 1}]
    assert body["states"]["SG"] == []


@pytest.mark.asyncio
async def test_facets_scoped_to_creator_for_non_superadmin():
    env = _FakeEnv()
    await _seed_businesses(env)
    headers = await _session(env, "user_a", "operator")
    resp = await handle(_FakeRequest(headers=headers), env, "/api/businesses/facets", "GET")
    body = json.loads(resp.body)
    assert resp.status == 200
    assert body["countries"] == [{"country": "BD", "count": 3}]
    assert set(body["states"]) == {"BD"}
