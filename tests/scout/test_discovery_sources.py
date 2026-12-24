"""Backup business sources: Geoapify, Foursquare and Apify."""

from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

import neocortex.scout.providers.apify as apify
import neocortex.scout.providers.foursquare as foursquare
import neocortex.scout.providers.geoapify as geoapify
from neocortex.db.session import Database
from neocortex.scout.enrichment.types import ProviderRotateError
from neocortex.scout.free_tier import FreeTierExhausted
from neocortex.scout.providers.google_places import map_place
from scout_fakes import FakeRawD1Binding

KEY = "key-123"
AUSTIN = {"country": "US", "states": ["Texas"], "cities": ["Austin"]}
TWO_CITIES = {"country": "US", "states": ["Texas"], "cities": ["Austin", "Dallas"]}
SHAPE = set(map_place({"id": "x", "displayName": {"text": "X"}}, "x"))

AREA = {"results": [{"place_id": "area-1", "country_code": "us"}]}
GEO_PLACE = {
    "place_id": "geo-1",
    "name": "Bright Dental",
    "formatted": "Bright Dental, 1 Main St, Austin, TX 78701, United States of America",
    "city": "Austin",
    "state": "Texas",
    "state_code": "TX",
    "country_code": "us",
    "postcode": "78701",
    "lat": 30.2,
    "lon": -97.7,
    "categories": ["healthcare", "healthcare.dentist"],
    "website": "https://www.bright.test/austin",
    "contact": {"phone": "+1-512-555-0100;+1-512-555-0101"},
}
FSQ_PLACE = {
    "fsq_place_id": "fsq-1",
    "name": "Bright Dental",
    "categories": [{"fsq_category_id": "c", "name": "Dentist"}],
    "location": {
        "formatted_address": "1 Main St, Austin, TX 78701",
        "locality": "Austin",
        "region": "TX",
        "postcode": "78701",
        "country": "US",
    },
    "latitude": 30.2,
    "longitude": -97.7,
    "tel": "(512) 555-0100",
    "website": "https://www.bright.test/austin",
}
MAPS_PLACE = {
    "placeId": "ChIJ1",
    "title": "Bright Dental",
    "address": "1 Main St, Austin, TX 78701",
    "city": "Austin",
    "state": "Texas",
    "postalCode": "78701",
    "countryCode": "US",
    "website": "https://www.bright.test/austin",
    "phone": "(512) 555-0100",
    "location": {"lat": 30.2, "lng": -97.7},
    "totalScore": 4.3,
    "reviewsCount": 43,
    "imagesCount": 80,
    "categories": ["Dentist"],
    "permanentlyClosed": False,
    "temporarilyClosed": False,
    "url": "https://www.google.com/maps/search/?api=1&query_place_id=ChIJ1",
}


class _Res:
    def __init__(self, data, status=200):
        self.status = status
        self._data = data

    async def json(self):
        return self._data

    async def text(self):
        return json.dumps(self._data)


class _Fetch:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def query(self, index):
        parts = parse_qs(urlsplit(self.calls[index][0]).query)
        return {name: values[0] for name, values in parts.items()}


def _env(**attrs):
    keys = {"GEOAPIFY_API_KEY": KEY, "FOURSQUARE_API_KEY": KEY, "APIFY_API_TOKEN": KEY}
    return SimpleNamespace(DB=FakeRawD1Binding(), **{**keys, **attrs})


async def _booked(env):
    rows = [
        dict(r)
        for r in env.DB._conn.execute(
            "SELECT credits_used FROM provider_usage WHERE operation = 'free_tier' ORDER BY rowid"
        ).fetchall()
    ]
    return [row["credits_used"] for row in rows]


def _wrap(module, place):
    """A successful search response holding `place`."""
    if module is geoapify:
        return _Res({"features": [{"properties": place}]})
    return _Res({"results": [place]} if module is foursquare else [place])


def _responses(module, place):
    return ([_Res(AREA)] if module is geoapify else []) + [_wrap(module, place)]


SOURCES = [
    pytest.param(geoapify, geoapify.GeoapifyProvider, GEO_PLACE, id="geoapify"),
    pytest.param(foursquare, foursquare.FoursquareProvider, FSQ_PLACE, id="foursquare"),
    pytest.param(apify, apify.ApifyPlacesProvider, MAPS_PLACE, id="apify"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_maps_to_the_google_places_shape(monkeypatch, module, provider, place):
    monkeypatch.setattr(module, "fetch", _Fetch(*_responses(module, place)))
    source = provider(_env())
    [found] = await source.search_businesses(
        industry="dental clinic", geography=AUSTIN, max_results=5
    )
    assert set(found) == SHAPE
    assert found["provider"] == source.name
    assert found["name"] == "Bright Dental"
    assert (found["city"], found["country"], found["postal_code"]) == ("Austin", "US", "78701")
    assert (found["latitude"], found["longitude"]) == (30.2, -97.7)
    assert found["domain"] == "bright.test"
    assert found["phone"].endswith("0100")
    assert found["industry"] == "dental clinic"
    assert found["types"]


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_bad_fields_never_crash_or_become_none(monkeypatch, module, provider, place):
    id_and_name = {"place_id", "fsq_place_id", "placeId", "name", "title"}
    for bad in (None, 7, "x", [], [None], {"a": None}, True):
        broken = {k: v if k in id_and_name else bad for k, v in place.items()}
        for key in ("date_closed", "unresolved_flags", "disused", "permanentlyClosed"):
            broken[key] = None
        monkeypatch.setattr(module, "fetch", _Fetch(*_responses(module, broken)))
        found = await provider(_env()).search_businesses(
            industry="dental clinic", geography={"cities": ["Austin"]}, max_results=5
        )
        assert len(found) == 1
        assert None not in found[0].values()
        assert found[0]["website_url"] == ""
    for junk in (None, [], "x", {"results": None, "features": 3}, [None, 4]):
        area = [_Res(AREA)] if module is geoapify else []
        monkeypatch.setattr(module, "fetch", _Fetch(*area, _Res(junk)))
        assert (
            await provider(_env()).search_businesses(
                industry="dental clinic", geography=AUSTIN, max_results=5
            )
            == []
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_places_without_id_or_in_another_country_are_dropped(
    monkeypatch, module, provider, place
):
    no_id = {k: v for k, v in place.items() if k not in ("place_id", "fsq_place_id", "placeId")}
    abroad = {**place, "country_code": "mx", "countryCode": "MX", "location": {"country": "MX"}}
    for bad in (no_id, abroad):
        monkeypatch.setattr(module, "fetch", _Fetch(*_responses(module, bad)))
        assert (
            await provider(_env()).search_businesses(
                industry="dental clinic", geography=AUSTIN, max_results=5
            )
            == []
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
@pytest.mark.parametrize("status", [400, 401, 402, 408, 429, 500])
async def test_http_errors_rotate_without_leaking_the_key(
    monkeypatch, module, provider, place, status
):
    fetch = _Fetch(_Res({"message": f"bad key {KEY}"}, status))
    monkeypatch.setattr(module, "fetch", fetch)
    with pytest.raises(ProviderRotateError) as err:
        await provider(_env()).search_businesses(
            industry="dental clinic", geography=AUSTIN, max_results=5
        )
    assert err.value.status == status
    assert "bad key" in str(err.value) and KEY not in str(err.value)
    assert KEY not in fetch.calls[0][0]
    assert KEY in json.dumps(fetch.calls[0][1]["headers"])


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_no_request_without_allowance_key_or_place(monkeypatch, module, provider, place):
    fetch = _Fetch()
    monkeypatch.setattr(module, "fetch", fetch)
    capped = _env(GEOAPIFY_CAP="0", FOURSQUARE_CAP="0", APIFY_CAP="0")
    with pytest.raises(FreeTierExhausted):
        await provider(capped).search_businesses(
            industry="dental clinic", geography=AUSTIN, max_results=5
        )
    unset = _env(GEOAPIFY_API_KEY="", FOURSQUARE_API_KEY="replace-me", APIFY_API_TOKEN="")
    assert provider(_env()).is_configured()
    assert not provider(unset).is_configured()
    for env, geography, limit in ((unset, AUSTIN, 5), (_env(), {}, 5), (_env(), AUSTIN, 0)):
        assert (
            await provider(env).search_businesses(
                industry="dental clinic", geography=geography, max_results=limit
            )
            == []
        )
    assert fetch.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_empty_city_moves_on_and_max_results_stops(monkeypatch, module, provider, place):
    empty = _Res([] if module is apify else {})
    fetch = _Fetch(*(_responses(module, place)[:-1] + [empty]), *_responses(module, place))
    monkeypatch.setattr(module, "fetch", fetch)
    details = []

    async def on_progress(event):
        details.append(event["detail"])

    three = {**TWO_CITIES, "cities": ["Austin", "Dallas", "Houston"]}
    found = await provider(_env()).search_businesses(
        industry="dental clinic", geography=three, max_results=1, on_progress=on_progress
    )
    assert len(found) == 1
    assert [d.rsplit(" · ")[-1] for d in details] == ["Austin", "Dallas"]


@pytest.mark.asyncio
@pytest.mark.parametrize("module,provider,place", SOURCES)
async def test_failure_in_a_later_city_keeps_paid_results(monkeypatch, module, provider, place):
    fetch = _Fetch(*_responses(module, place), _Res({}, 500))
    monkeypatch.setattr(module, "fetch", fetch)
    found = await provider(_env()).search_businesses(
        industry="dental clinic", geography=TWO_CITIES, max_results=5
    )
    assert len(found) == 1


@pytest.mark.asyncio
async def test_geoapify_request_and_credits(monkeypatch):
    env = _env()
    fetch = _Fetch(*_responses(geoapify, GEO_PLACE))
    monkeypatch.setattr(geoapify, "fetch", fetch)
    await geoapify.GeoapifyProvider(env).search_businesses(
        industry="Dental clinic", geography=AUSTIN, max_results=41
    )
    assert fetch.calls[0][0].startswith("https://api.geoapify.com/v1/geocode/search?")
    area = fetch.query(0)
    assert area["text"] == "Austin, Texas, United States"
    assert (area["type"], area["filter"], area["format"]) == ("city", "countrycode:us", "json")
    assert fetch.calls[1][0].startswith("https://api.geoapify.com/v2/places?")
    search = fetch.query(1)
    assert search["categories"] == "healthcare.dentist"
    assert (search["filter"], search["limit"]) == ("place:area-1", "41")
    assert "name" not in search
    assert fetch.calls[1][1]["headers"] == {"x-api-key": KEY}
    # 1 for the city, then 1 per 20 places asked for.
    assert await _booked(env) == [1, 3]


@pytest.mark.asyncio
async def test_geoapify_unknown_industry_or_city_costs_no_search(monkeypatch):
    env = _env()
    abroad = {"results": [{"place_id": "area-2", "country_code": "mx"}]}
    fetch = _Fetch(_Res({"results": []}), _Res(abroad))
    monkeypatch.setattr(geoapify, "fetch", fetch)
    source = geoapify.GeoapifyProvider(env)
    for industry in ("solar installer", "dental supply company"):
        assert await source.search_businesses(
            industry=industry, geography=AUSTIN, max_results=5
        ) == []
    assert fetch.calls == [] and await _booked(env) == []
    assert await source.search_businesses(
        industry="dentist", geography=TWO_CITIES, max_results=5
    ) == []
    assert await _booked(env) == [1, 1]


@pytest.mark.asyncio
async def test_geoapify_trades_without_category_match_on_the_name(monkeypatch):
    places = [
        {**GEO_PLACE, "place_id": "a", "name": "Lone Star HVAC", "website": "",
         "datasource": {"raw": {"contact:website": "http://lonestar.test"}}},
        {**GEO_PLACE, "place_id": "b", "name": "City Library"},
        {**GEO_PLACE, "place_id": "c", "name": "Old HVAC", "disused": True},
    ]
    fetch = _Fetch(_Res(AREA), _Res({"features": [{"properties": p} for p in places]}))
    monkeypatch.setattr(geoapify, "fetch", fetch)
    found = await geoapify.GeoapifyProvider(_env()).search_businesses(
        industry="HVAC contractor", geography=AUSTIN, max_results=5
    )
    assert fetch.query(1)["name"] == "hvac"
    assert [f["name"] for f in found] == ["Lone Star HVAC"]
    assert found[0]["website_url"] == "http://lonestar.test"
    assert found[0]["phone"] == "+1-512-555-0100"


@pytest.mark.parametrize(
    "industry,categories",
    [
        ("Barber shop", "service.beauty.hairdresser"),
        ("sports bar", "catering.bar,catering.pub"),
        ("Italian restaurants", "catering.restaurant.italian"),
        ("credit services", ""),
        ("hospitality", ""),
        ("restaurant equipment", ""),
    ],
)
def test_match_industry(industry, categories):
    assert geoapify.match_industry(industry) == (categories, "")


@pytest.mark.asyncio
async def test_foursquare_request_uses_free_fields_only(monkeypatch):
    env = _env()
    fetch = _Fetch(_Res({"results": [
        FSQ_PLACE,
        {**FSQ_PLACE, "fsq_place_id": "2", "date_closed": "2024-01-01"},
        {**FSQ_PLACE, "fsq_place_id": "3", "unresolved_flags": ["closed"]},
    ]}))
    monkeypatch.setattr(foursquare, "fetch", fetch)
    found = await foursquare.FoursquareProvider(env).search_businesses(
        industry="HVAC contractor", geography=AUSTIN, max_results=80
    )
    assert [f["provider_record_id"] for f in found] == ["fsq-1"]
    url, request = fetch.calls[0]
    assert url.startswith("https://places-api.foursquare.com/places/search?")
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert request["headers"]["X-Places-Api-Version"] == "2025-06-17"
    query = fetch.query(0)
    assert (query["query"], query["near"]) == ("HVAC contractor", "Austin, Texas, United States")
    assert query["limit"] == "50"
    premium = {"rating", "stats", "hours", "photos", "popularity", "price", "description",
               "tastes", "tips", "attributes", "menu", "hours_popular", "veracity_rating",
               "place_actions"}
    assert not premium & set(query["fields"].split(","))
    assert await _booked(env) == [1]


@pytest.mark.asyncio
async def test_apify_run_cannot_cost_more_than_was_booked(monkeypatch):
    env = _env()
    fetch = _Fetch(_Res([
        MAPS_PLACE,
        {**MAPS_PLACE, "placeId": "2", "permanentlyClosed": True},
        {**MAPS_PLACE, "placeId": "3", "temporarilyClosed": True},
    ]))
    monkeypatch.setattr(apify, "fetch", fetch)
    found = await apify.ApifyPlacesProvider(env).search_businesses(
        industry="HVAC contractor", geography=AUSTIN, max_results=200
    )
    assert [f["provider_record_id"] for f in found] == ["ChIJ1", "3"]
    assert (found[0]["rating"], found[0]["review_count"]) == (4.3, 43)
    assert found[0]["google_maps_uri"] == MAPS_PLACE["url"]
    assert [f["business_status"] for f in found] == ["OPERATIONAL", "CLOSED_TEMPORARILY"]
    query = fetch.query(0)
    assert await _booked(env) == [float(query["maxTotalChargeUsd"])] == [0.25005]
    assert int(query["timeout"]) < 300
    assert query["memory"] == "1024"
    url, request = fetch.calls[0]
    assert urlsplit(url).path.endswith("/run-sync-get-dataset-items")
    assert request["method"] == "POST"
    assert json.loads(request["body"]) == {
        "searchStringsArray": ["HVAC contractor"],
        "maxCrawledPlacesPerSearch": 50,
        "language": "en",
        "countryCode": "us",
        "state": "Texas",
        "city": "Austin",
    }


@pytest.mark.asyncio
async def test_apify_run_over_the_dollar_cap_is_not_started(monkeypatch):
    fetch = _Fetch()
    monkeypatch.setattr(apify, "fetch", fetch)
    env = _env(APIFY_CAP="0.2")
    with pytest.raises(FreeTierExhausted):
        await apify.ApifyPlacesProvider(env).search_businesses(
            industry="dentist", geography=AUSTIN, max_results=50
        )
    assert fetch.calls == [] and await _booked(env) == []
