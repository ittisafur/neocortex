"""Request shapes the contact-finder APIs document, and error reporting."""

from __future__ import annotations

import json
import time

import pytest

import neocortex.scout.enrichment.pdl as pdl
import neocortex.scout.providers.google_places as google_places
from neocortex.scout.enrichment.types import ProviderRotateError
from neocortex.scout.website_signals import extract_contact_hits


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


class _Env:
    PDL_API_KEY = "pdl-secret"


_INPUT = {"domain": "acme.test", "titles": ["Owner"]}


@pytest.mark.asyncio
async def test_pdl_sends_only_supported_clauses(monkeypatch):
    fetch = _Fetch(_Res({"data": []}))
    monkeypatch.setattr(pdl, "fetch", fetch)
    await pdl.PdlProvider(_Env()).find_people(_INPUT)
    assert "minimum_should_match" not in fetch.calls[0][1]["body"]
    assert "match_phrase" in fetch.calls[0][1]["body"]


@pytest.mark.asyncio
async def test_pdl_404_means_no_people(monkeypatch):
    monkeypatch.setattr(pdl, "fetch", _Fetch(_Res({}, 404)))
    assert await pdl.PdlProvider(_Env()).find_people(_INPUT) == []


@pytest.mark.asyncio
async def test_provider_error_keeps_reason_but_not_secrets(monkeypatch):
    body = {"message": "bad query for pdl-secret by me@corp.test"}
    monkeypatch.setattr(pdl, "fetch", _Fetch(_Res(body, 400)))
    with pytest.raises(ProviderRotateError) as err:
        await pdl.PdlProvider(_Env()).find_people(_INPUT)
    assert "bad query" in str(err.value)
    assert "pdl-secret" not in str(err.value)
    assert "me@corp.test" not in str(err.value)


@pytest.mark.asyncio
async def test_places_follows_next_page(monkeypatch):
    def page(start, token=""):
        places = [
            {"id": str(i), "displayName": {"text": f"B{i}"}}
            for i in range(start, start + 20)
        ]
        return _Res({"places": places, "nextPageToken": token})

    fetch = _Fetch(page(0, "p2"), page(20, "p3"))
    monkeypatch.setattr(google_places, "fetch", fetch)
    found = await google_places.GooglePlacesProvider("k").search_businesses(
        industry="HVAC", geography={"country": "US"}, max_results=30
    )
    assert len(found) == 40  # same two pages; extras are replacement spares
    assert json.loads(fetch.calls[1][1]["body"])["pageToken"] == "p2"
    assert "nextPageToken" in fetch.calls[0][1]["headers"]["X-Goog-FieldMask"]


def test_contact_extraction_is_fast_on_long_blank_runs():
    started = time.perf_counter()
    hits = extract_contact_hits("<p>" + " " * 200_000 + "a [at] b [dot] com</p>", "/")
    assert time.perf_counter() - started < 1
    assert hits[0]["value"] == "a@b.com"


def test_email_matching_is_fast_on_long_address_runs():
    started = time.perf_counter()
    extract_contact_hits("<p>" + "a" * 200_000 + "</p>", "/")
    extract_contact_hits("<p>x@" + "a." * 100_000 + "</p>", "/")
    assert time.perf_counter() - started < 1


@pytest.mark.asyncio
async def test_pdl_hidden_details_are_blank_not_a_crash(monkeypatch):
    row = {"full_name": "ada owner", "work_email": True, "mobile_phone": True}
    monkeypatch.setattr(pdl, "fetch", _Fetch(_Res({"data": [row]})))
    [person] = await pdl.PdlProvider(_Env()).find_people(_INPUT)
    assert person["full_name"] == "ada owner"
    assert person["email"] == "" and person["phone"] == ""
