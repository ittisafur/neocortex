"""Email finders (Hunter, Tomba, Treg) and verifiers (ZeroBounce, Verifalia)."""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

import neocortex.scout.enrichment.hunter as hunter
import neocortex.scout.enrichment.tomba as tomba
import neocortex.scout.enrichment.treg as treg
import neocortex.scout.enrichment.verifalia as verifalia
import neocortex.scout.enrichment.zerobounce as zerobounce
from neocortex.db.session import Database
from neocortex.scout.enrichment.types import ProviderRotateError
from neocortex.scout.free_tier import FreeTierExhausted
from scout_fakes import FakeRawD1Binding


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


_SECRETS = {
    "HUNTER_API_KEY": "hunter-secret",
    "TOMBA_API_KEY": "tomba-secret",
    "TOMBA_API_SECRET": "tomba-secret-2",
    "TREG_API_KEY": "treg-secret",
    "ZEROBOUNCE_API_KEY": "zb-secret",
    "VERIFALIA_USERNAME": "verifalia-user",
    "VERIFALIA_PASSWORD": "verifalia-secret",
}
_FINDERS = {
    "hunter": (hunter, hunter.HunterProvider),
    "tomba": (tomba, tomba.TombaProvider),
    "treg": (treg, treg.TregProvider),
}
_VERIFIERS = {
    "zerobounce": (zerobounce, zerobounce.ZeroBounceProvider),
    "verifalia": (verifalia, verifalia.VerifaliaProvider),
}
_ALL = {**_FINDERS, **_VERIFIERS}

_INPUT = {"domain": "acme.test", "company_name": "Acme", "titles": ["Owner", "CEO"]}
_JANE = {
    "full_name": "Jane Doe",
    "first_name": "Jane",
    "last_name": "Doe",
    "title": "Owner",
    "email": "",
    "linkedin_url": "https://www.linkedin.com/in/janedoe",
}
_KNOWN = {**_INPUT, "known_people": [_JANE, {**_JANE, "first_name": "John"}]}

# (found, not found) answers of each finder's person lookup.
_LOOKUP = {
    "hunter": (
        {"data": {"email": "Jane@acme.test", "score": 90, "position": "CEO"}},
        {"data": {"email": None, "score": None}},
    ),
    "tomba": (
        {"data": {"email": "Jane@acme.test", "score": 90, "position": "CEO"}},
        {"data": {"email": None, "score": 0}},
    ),
    "treg": (
        {"output": {"email": "Jane@acme.test", "confidence": 0.9}, "_treg": {}},
        {"output": {"email": None}, "_treg": {}},
    ),
}
_EMPTY_SEARCH = {
    "hunter": {"data": {"emails": []}},
    "tomba": {"data": {"emails": []}},
    "treg": {"data": []},
}


def _setup(monkeypatch, name, *responses, **attrs):
    module, cls = _ALL[name]
    fetch = _Fetch(*responses)
    monkeypatch.setattr(module, "fetch", fetch)
    env = SimpleNamespace(DB=FakeRawD1Binding(), **{**_SECRETS, **attrs})
    return cls(env), fetch, env


async def _use(provider):
    if hasattr(provider, "verify_email"):
        return await provider.verify_email("jane@acme.test")
    return await provider.find_people(_INPUT)


async def _booked(env, provider):
    rows = [
        dict(r)
        for r in env.DB._conn.execute(
            "SELECT credits_used FROM provider_usage "
            "WHERE provider = ? AND operation = 'free_tier' ORDER BY rowid",
            (provider,),
        ).fetchall()
    ]
    return [r["credits_used"] for r in rows]


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


# --- every provider -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _ALL)
@pytest.mark.parametrize("status", [400, 401, 402, 429, 500])
async def test_http_error_rotates_without_leaking_keys(monkeypatch, name, status):
    body = {"message": "refused " + " ".join(_SECRETS.values())}
    provider, fetch, _ = _setup(monkeypatch, name, _Res(body, status))
    with pytest.raises(ProviderRotateError) as err:
        await _use(provider)
    assert err.value.status == status
    assert "refused" in str(err.value)
    for value in _SECRETS.values():
        if name in value or (name == "zerobounce" and value == "zb-secret"):
            assert value not in str(err.value)
            assert value not in fetch.calls[0][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _ALL)
async def test_cap_reached_sends_nothing(monkeypatch, name):
    provider, fetch, env = _setup(monkeypatch, name, **{f"{name.upper()}_CAP": "0"})
    with pytest.raises(FreeTierExhausted):
        await _use(provider)
    assert fetch.calls == []
    assert await _booked(env, name) == []


@pytest.mark.parametrize(
    "name,key",
    [
        ("hunter", "HUNTER_API_KEY"),
        ("tomba", "TOMBA_API_KEY"),
        ("tomba", "TOMBA_API_SECRET"),
        ("treg", "TREG_API_KEY"),
        ("zerobounce", "ZEROBOUNCE_API_KEY"),
        ("verifalia", "VERIFALIA_USERNAME"),
        ("verifalia", "VERIFALIA_PASSWORD"),
    ],
)
def test_needs_every_credential(monkeypatch, name, key):
    assert _setup(monkeypatch, name)[0].is_configured()
    assert not _setup(monkeypatch, name, **{key: "replace-me"})[0].is_configured()


# --- finders: a person we already know ------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _FINDERS)
async def test_known_person_is_looked_up_first_and_alone(monkeypatch, name):
    provider, fetch, env = _setup(monkeypatch, name, _Res(_LOOKUP[name][0]))
    [person] = await provider.find_people(_KNOWN)
    assert len(fetch.calls) == 1
    assert len(await _booked(env, name)) == 1
    assert person["email"] == "jane@acme.test"
    assert person["full_name"] == "Jane Doe"
    assert person["title"] == "Owner"
    assert person["linkedin_url"] == _JANE["linkedin_url"]
    assert person["source_provider"] == name
    assert person["confidence"] == pytest.approx(0.9)
    assert None not in person.values()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _FINDERS)
@pytest.mark.parametrize("miss", ["empty", "opted_out"])
async def test_unfound_person_falls_back_to_the_company(monkeypatch, name, miss):
    first = _Res(_LOOKUP[name][1]) if miss == "empty" else _Res({}, 451)
    provider, fetch, env = _setup(monkeypatch, name, first, _Res(_EMPTY_SEARCH[name]))
    assert await provider.find_people(_KNOWN) == []
    # One person at most, then the company search.
    assert len(fetch.calls) == 2
    assert len(await _booked(env, name)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _FINDERS)
@pytest.mark.parametrize(
    "known",
    [None, [], ["Jane"], [{**_JANE, "last_name": None}], [{**_JANE, "email": "j@a.test"}]],
)
async def test_unusable_known_people_go_straight_to_search(monkeypatch, name, known):
    provider, fetch, _ = _setup(monkeypatch, name, _Res(_EMPTY_SEARCH[name]))
    assert await provider.find_people({**_INPUT, "known_people": known}) == []
    assert len(fetch.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _FINDERS)
@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {"data": None, "output": None},
        {"data": "x", "output": "x"},
        {"data": {"emails": "x", "email": 5}, "output": {"email": 5}},
        {"data": {"emails": [None, "x"], "email": {}}, "output": []},
    ],
)
async def test_malformed_finder_answers_find_nobody(monkeypatch, name, body):
    provider, _, _ = _setup(monkeypatch, name, _Res(body), _Res(body))
    assert await provider.find_people(_KNOWN) == []


# --- Hunter ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_hunter_requests_and_mapping(monkeypatch):
    rows = [
        {
            "value": "Ada@acme.test",
            "first_name": "Ada",
            "last_name": "Low",
            "position": "CEO",
            "phone_number": None,
            "linkedin": None,
            "confidence": 92,
        },
        {"value": "bo@acme.test", "first_name": None, "confidence": "high"},
    ]
    provider, fetch, env = _setup(
        monkeypatch, "hunter", _Res(_LOOKUP["hunter"][1]), _Res({"data": {"emails": rows}})
    )
    ada, bo = await provider.find_people(_KNOWN)
    assert (ada["email"], ada["full_name"], ada["title"]) == (
        "ada@acme.test",
        "Ada Low",
        "CEO",
    )
    assert ada["confidence"] == pytest.approx(0.92)
    assert bo["confidence"] == pytest.approx(0.6)
    assert None not in ada.values() and None not in bo.values()

    (finder_url, finder), (search_url, search) = fetch.calls
    assert urlparse(finder_url).path == "/v2/email-finder"
    assert _query(finder_url) == {
        "domain": "acme.test",
        "first_name": "Jane",
        "last_name": "Doe",
    }
    assert urlparse(search_url).path == "/v2/domain-search"
    assert _query(search_url)["limit"] == "5"
    for call in (finder, search):
        assert call["headers"]["X-API-KEY"] == "hunter-secret"
    # A title-filtered search can cost one credit per returned email.
    assert await _booked(env, "hunter") == [1, 1]


@pytest.mark.asyncio
async def test_hunter_unfiltered_search_books_one_credit(monkeypatch):
    provider, _, env = _setup(monkeypatch, "hunter", _Res(_EMPTY_SEARCH["hunter"]))
    await provider.find_people({"domain": "acme.test"})
    assert await _booked(env, "hunter") == [1]


# --- Tomba ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_tomba_requests_and_ranking(monkeypatch):
    rows = [
        {"email": f"p{n}@acme.test", "position": "Engineer", "score": 90 + n}
        for n in range(6)
    ]
    rows.append(
        {
            "email": "Ada@acme.test",
            "first_name": "Ada",
            "last_name": "Low",
            "full_name": None,
            "position": "Co-Owner",
            "linkedin": "https://www.linkedin.com/in/ada",
            "phone_number": True,
            "score": 40,
        }
    )
    provider, fetch, env = _setup(
        monkeypatch, "tomba", _Res(_LOOKUP["tomba"][1]), _Res({"data": {"emails": rows}})
    )
    people = await provider.find_people(_KNOWN)
    assert len(people) == 5
    assert people[0]["email"] == "ada@acme.test"
    assert people[0]["full_name"] == "Ada Low"
    assert people[0]["phone"] == ""
    assert people[1]["email"] == "p5@acme.test"

    (finder_url, finder), (search_url, _) = fetch.calls
    assert finder_url.startswith("https://api.tomba.io/v1/email-finder?")
    assert _query(finder_url)["last_name"] == "Doe"
    assert finder["headers"] == {
        "X-Tomba-Key": "tomba-secret",
        "X-Tomba-Secret": "tomba-secret-2",
    }
    assert urlparse(search_url).path == "/v1/domain-search"
    # The free plan refuses more than 10.
    assert _query(search_url) == {
        "domain": "acme.test",
        "limit": "10",
        "type": "personal",
    }
    assert await _booked(env, "tomba") == [1, 1]


@pytest.mark.asyncio
async def test_tomba_bad_key_sent_as_400_counts_as_refused(monkeypatch):
    body = {"errors": {"type": "authentication_failed", "message": "no", "code": 400}}
    provider, _, _ = _setup(monkeypatch, "tomba", _Res(body, 400))
    with pytest.raises(ProviderRotateError) as err:
        await provider.find_people(_INPUT)
    assert err.value.status == 401


# --- Treg -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_treg_requests_are_capped_and_mapped(monkeypatch):
    rows = [
        {
            "name": "Ada Low",
            "title": "owner",
            "email": {"value": "ada@acme.test", "status": "valid"},
            "linkedin": "https://www.linkedin.com/in/ada",
        },
        {"name": "Bo Private", "email": {"value": "bo@gmail.com"}, "linkedin": "bo"},
        {"name": None, "email": None, "linkedin": None, "title": 5},
    ]
    provider, fetch, env = _setup(
        monkeypatch, "treg", _Res(_LOOKUP["treg"][1]), _Res({"data": rows})
    )
    ada, bo = await provider.find_people(_KNOWN)
    assert (ada["first_name"], ada["last_name"]) == ("Ada", "Low")
    assert ada["email"] == "ada@acme.test"
    # A private mailbox and a bare slug are not kept.
    assert bo["email"] == "" and bo["linkedin_url"] == ""

    (find_url, find), (search_url, search) = fetch.calls
    assert find_url == "https://treg.to/call/treg.people.email.find"
    assert find["method"] == "POST"
    assert json.loads(find["body"]) == {
        "domain": "acme.test",
        "first_name": "Jane",
        "last_name": "Doe",
    }
    assert find["headers"]["X-Treg-Route"] == "flash"
    assert search_url == "https://treg.to/call/crawl4ai.people.search"
    assert json.loads(search["body"]) == {
        "where": {"company": {"domain": "acme.test"}, "person": {"title": "Owner"}},
        "limit": 5,
    }
    for call in (find, search):
        assert call["headers"]["X-Treg-Token"] == "treg-secret"
        assert call["headers"]["X-Treg-Route-Max-Cost"] == "0.005"
    assert await _booked(env, "treg") == [0.005, 0.005]


@pytest.mark.asyncio
async def test_treg_ignores_an_address_at_another_company(monkeypatch):
    provider, _, _ = _setup(
        monkeypatch,
        "treg",
        _Res({"output": {"email": "jane@former.test"}}),
        _Res({"data": []}),
    )
    assert await provider.find_people(_KNOWN) == []


# --- ZeroBounce -----------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body,expected",
    [
        ({"status": "valid"}, "valid"),
        ({"status": "catch-all"}, "catch_all"),
        ({"status": "spamtrap"}, "invalid"),
        ({"status": "do_not_mail"}, "invalid"),
        ({"status": "do_not_mail", "sub_status": "role_based"}, "unknown"),
        (
            {"status": "do_not_mail", "sub_status": "role_based_catch_all"},
            "catch_all",
        ),
        ({"status": "do_not_mail", "sub_status": "toxic"}, "invalid"),
        ({"status": "unknown"}, "unknown"),
        ({"status": None}, "unknown_provider"),
        ({"status": 5}, "unknown_provider"),
        ([], "unknown_provider"),
    ],
)
async def test_zerobounce_mapping(monkeypatch, body, expected):
    provider, fetch, env = _setup(monkeypatch, "zerobounce", _Res(body))
    assert await provider.verify_email("a+b@acme.test") == expected
    url, call = fetch.calls[0]
    assert url == "https://api.zerobounce.net/v2/validate"
    assert parse_qs(call["body"]) == {
        "api_key": ["zb-secret"],
        "email": ["a+b@acme.test"],
    }
    assert await _booked(env, "zerobounce") == [1]


@pytest.mark.asyncio
async def test_zerobounce_error_inside_a_200_rotates(monkeypatch):
    body = {"error": "Invalid API Key or your account ran out of credits"}
    provider, _, _ = _setup(monkeypatch, "zerobounce", _Res(body))
    with pytest.raises(ProviderRotateError):
        await provider.verify_email("a@acme.test")


# --- Verifalia ------------------------------------------------------------


def _job(status="Completed", entry=None):
    job = {"overview": {"id": "job/1", "status": status}}
    if entry is not None:
        job["entries"] = {"data": [entry]}
    return job


@pytest.fixture
def no_sleep(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda *_a: real_sleep(0))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,classification,expected",
    [
        ("Success", "Deliverable", "valid"),
        ("ServerIsCatchAll", "Risky", "catch_all"),
        # An account can redefine what counts as deliverable.
        ("ServerIsCatchAll", "Deliverable", "catch_all"),
        ("MailboxDoesNotExist", "Undeliverable", "invalid"),
        ("MailExchangerIsHoneypot", "Risky", "invalid"),
        ("MailboxValidationTimeout", "Unknown", "unknown"),
        ("SomethingNew", "Deliverable", "unknown"),
        (None, None, "unknown"),
        ({}, [], "unknown"),
    ],
)
async def test_verifalia_mapping(monkeypatch, status, classification, expected):
    entry = {"status": status, "classification": classification}
    provider, fetch, env = _setup(monkeypatch, "verifalia", _Res(_job(entry=entry)))
    assert await provider.verify_email("jane@acme.test") == expected
    url, call = fetch.calls[0]
    assert url.startswith("https://api.verifalia.com/v2.7/email-validations?waitTime=")
    assert call["method"] == "POST"
    assert json.loads(call["body"]) == {
        "entries": [{"inputData": "jane@acme.test"}],
        "quality": "Standard",
    }
    scheme, _, token = call["headers"]["Authorization"].partition(" ")
    assert scheme == "Basic"
    assert base64.b64decode(token) == b"verifalia-user:verifalia-secret"
    assert await _booked(env, "verifalia") == [1]


@pytest.mark.asyncio
async def test_verifalia_polls_until_done_for_one_credit(monkeypatch, no_sleep):
    done = _job(entry={"status": "Success", "classification": "Deliverable"})
    provider, fetch, env = _setup(
        monkeypatch, "verifalia", _Res(_job("InProgress"), 202), _Res(done)
    )
    assert await provider.verify_email("jane@acme.test") == "valid"
    assert "/email-validations/job%2F1?" in fetch.calls[1][0]
    assert fetch.calls[1][1]["method"] == "GET"
    assert await _booked(env, "verifalia") == [1]


@pytest.mark.asyncio
async def test_verifalia_gives_up_on_a_slow_job(monkeypatch, no_sleep):
    slow = [_Res(_job("InProgress"), 202) for _ in range(3)]
    provider, fetch, _ = _setup(monkeypatch, "verifalia", *slow)
    assert await provider.verify_email("jane@acme.test") == "unknown"
    assert len(fetch.calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body", [None, [], {"overview": 1, "entries": 1}, {"entries": {"data": ["x"]}}]
)
async def test_verifalia_malformed_answer_is_unknown(monkeypatch, body):
    provider, _, _ = _setup(monkeypatch, "verifalia", _Res(body))
    assert await provider.verify_email("jane@acme.test") == "unknown"


# --- Treg verifier --------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body,expected",
    [
        ({"output": {"valid": True, "status": "valid"}}, "valid"),
        ({"output": {"valid": False, "status": "invalid"}}, "invalid"),
        ({"output": {"valid": False, "status": "catch_all"}}, "catch_all"),
        ({"output": {"valid": False, "status": "unknown"}}, "unknown"),
        ({"output": {"valid": True}}, "valid"),
        ({"output": {}}, "unknown"),
        ({}, "unknown"),
    ],
)
async def test_treg_verify_mapping_and_cost(monkeypatch, body, expected):
    fetch = _Fetch(_Res(body))
    monkeypatch.setattr(treg, "fetch", fetch)
    env = SimpleNamespace(DB=FakeRawD1Binding(), **_SECRETS)
    assert await treg.TregVerifier(env).verify_email("jane@acme.test") == expected
    url, call = fetch.calls[0]
    assert url == "https://treg.to/call/treg.people.email.verify"
    assert json.loads(call["body"]) == {"email": "jane@acme.test"}
    assert call["headers"]["X-Treg-Token"] == "treg-secret"
    assert call["headers"]["X-Treg-Route-Max-Cost"] == "0.002"
    assert await _booked(env, "treg") == [0.002]


@pytest.mark.asyncio
async def test_treg_verify_http_error_rotates_without_the_key(monkeypatch):
    fetch = _Fetch(_Res({"message": "nope treg-secret"}, 402))
    monkeypatch.setattr(treg, "fetch", fetch)
    env = SimpleNamespace(DB=FakeRawD1Binding(), **_SECRETS)
    with pytest.raises(ProviderRotateError) as err:
        await treg.TregVerifier(env).verify_email("jane@acme.test")
    assert err.value.status == 402
    assert "treg-secret" not in str(err.value)


# --- MillionVerifier ------------------------------------------------------


@pytest.mark.asyncio
async def test_millionverifier_error_in_200_is_refused_without_the_key(monkeypatch):
    import neocortex.scout.enrichment.millionverifier as millionverifier

    fetch = _Fetch(_Res({"error": "Invalid API Key mv-secret", "result": ""}))
    monkeypatch.setattr(millionverifier, "fetch", fetch)
    env = SimpleNamespace(MILLIONVERIFIER_API_KEY="mv-secret")
    with pytest.raises(ProviderRotateError) as err:
        await millionverifier.MillionVerifierProvider(env).verify_email("a@acme.test")
    assert err.value.status == 402
    assert "mv-secret" not in str(err.value)
    assert "Invalid API Key" not in str(err.value)
