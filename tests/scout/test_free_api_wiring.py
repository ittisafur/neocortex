"""How the free APIs are combined: source order, top-ups and where paid
lookups are spent. Each provider has its own request/response tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import neocortex.scout.discovery as discovery
import neocortex.scout.research as research
from neocortex.db.session import Database
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.lead_scores import LeadScoresRepo
from neocortex.scout.enrichment.provider_throttle import create_memory_kv
from neocortex.scout.enrichment.router import EnrichmentRouter
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    dedupe_people,
    enrich_person,
)
from neocortex.scout.enrichment_service import WEBSITE_ONLY_NOTE, run_business_enrichment
from neocortex.scout.dedupe import find_duplicate_business_id
from neocortex.scout.free_tier import spend
from neocortex.scout.normalize import is_shared_host
from scout_fakes import FakeRawD1Binding


def _env(**attrs):
    return SimpleNamespace(DB=FakeRawD1Binding(), CACHE=create_memory_kv(), **attrs)


def _biz(provider, n, **extra):
    return {
        "provider": provider,
        "provider_record_id": f"{provider}-{n}",
        "name": f"{provider} {n}",
        "address": f"{n} Main St",
        "phone": "",
        "domain": "",
        "website_url": "",
        **extra,
    }


class _Source:
    def __init__(self, name, items=(), error=None):
        self.name, self.items, self.error, self.calls = name, list(items), error, 0

    async def search_businesses(self, **_kw):
        self.calls += 1
        if self.error:
            raise self.error
        return self.items


async def _find(monkeypatch, env, sources, max_results=3):
    monkeypatch.setattr(discovery, "_sources", lambda _env: sources)
    return await discovery._find_businesses(
        env, industry="HVAC", geography={"country": "US"}, max_results=max_results
    )


@pytest.mark.asyncio
async def test_enough_google_results_spend_no_backup(monkeypatch):
    google = _Source("google_places", [_biz("google_places", n) for n in range(6)])
    backup = _Source("geoapify", [_biz("geoapify", 1)])
    # N=3 plus up to 3 spares from the same search; Google already filled that.
    assert len(await _find(monkeypatch, _env(), [google, backup])) == 6
    assert backup.calls == 0


@pytest.mark.asyncio
async def test_backup_tops_up_without_repeating_a_business(monkeypatch):
    google = _Source("google_places", [_biz("google_places", 1, phone="(512) 555-0100")])
    backup = _Source(
        "geoapify",
        [_biz("geoapify", 1, phone="+1 512 555 0100"), _biz("geoapify", 2), _biz("geoapify", 3)],
    )
    found = await _find(monkeypatch, _env(), [google, backup], max_results=2)
    # Duplicate phone is dropped; extras fill the spare slots.
    assert [b["provider_record_id"] for b in found] == [
        "google_places-1",
        "geoapify-2",
        "geoapify-3",
    ]


@pytest.mark.asyncio
async def test_apify_only_when_google_could_not_answer(monkeypatch):
    google = _Source("google_places", [_biz("google_places", 1)])
    apify = _Source("apify", [_biz("apify", 1)])
    await _find(monkeypatch, _env(), [google, apify])
    assert apify.calls == 0
    down = _Source("google_places", error=RuntimeError("down"))
    assert len(await _find(monkeypatch, _env(), [down, apify])) == 1


@pytest.mark.asyncio
async def test_fails_only_when_every_source_fails(monkeypatch):
    down = [_Source(n, error=RuntimeError(f"{n} down")) for n in ("google_places", "geoapify")]
    with pytest.raises(RuntimeError, match="google_places down; geoapify down"):
        await _find(monkeypatch, _env(), down)


@pytest.mark.asyncio
async def test_refused_key_does_not_use_up_the_allowance(monkeypatch):
    env = _env(GEOAPIFY_CAP="1")

    class _BadKey(_Source):
        async def search_businesses(self, **_kw):
            await spend(env, "geoapify")
            raise ProviderRotateError("Geoapify HTTP 401", 401)

    ok = _Source("foursquare", [_biz("foursquare", 1)])
    await _find(monkeypatch, env, [_BadKey("geoapify"), ok])
    await spend(env, "geoapify")


@pytest.mark.asyncio
async def test_empty_backup_does_not_hide_a_google_failure(monkeypatch):
    down = _Source("google_places", error=RuntimeError("google down"))
    with pytest.raises(RuntimeError, match="google down"):
        await _find(monkeypatch, _env(), [down, _Source("geoapify")])


@pytest.mark.asyncio
async def test_no_results_without_a_failure_is_not_an_error(monkeypatch):
    assert await _find(monkeypatch, _env(), [_Source("google_places"), _Source("geoapify")]) == []


def test_backup_ids_are_never_stored_as_google_ids():
    assert discovery._google_place_id(_biz("geoapify", 1)) == ""
    assert discovery._google_place_id(_biz("apify", 1)) == "apify-1"


class _Finder:
    def __init__(self, name, people=(), error=None):
        self.name, self.people, self.error, self.inputs = name, list(people), error, []

    def is_configured(self):
        return True

    async def find_people(self, input):
        self.inputs.append(input)
        if self.error:
            raise self.error
        return self.people


@pytest.mark.asyncio
async def test_named_owner_is_handed_to_the_email_finders():
    router = EnrichmentRouter(_env())
    owner = enrich_person(source_provider="web_search", full_name="Jane Doe", title="Owner",
                          linkedin_url="https://www.linkedin.com/in/janedoe")
    found = enrich_person(source_provider="hunter", full_name="Jane Doe", email="jane@acme.test")
    hunter, after = _Finder("hunter", [found]), _Finder("tomba")
    router.finders = [_Finder("web_search", [owner]), hunter, after]
    router.verifiers = []
    people = await router.enrich_business("biz", {"domain": "acme.test"})
    assert hunter.inputs[0]["known_people"] == [owner]
    assert after.inputs == []
    assert len(people) == 1
    assert people[0]["email"] == "jane@acme.test"
    assert people[0]["title"] == "Owner"
    assert people[0]["linkedin_url"].endswith("/janedoe")


def test_dedupe_keeps_different_people_apart():
    people = dedupe_people([
        enrich_person(source_provider="a", full_name="Jane Doe", email="jane@acme.test"),
        enrich_person(source_provider="b", full_name="John Roe"),
        enrich_person(source_provider="c", email="info@acme.test"),
        enrich_person(source_provider="d", phone="555"),
    ])
    assert len(people) == 4


async def _lead(env, score):
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="Acme", domain="acme.test", website_url="https://acme.test")
    await _score(env, biz["id"], score)
    return biz["id"]


async def _score(env, business_id, score):
    await LeadScoresRepo(Database(env.DB)).upsert(
        business_id, overall_score=score, fit_score=0, need_score=0, timing_score=0,
        contactability_score=0, service_fit_score=0, confidence_score=0,
        explanation=[], model_version="",
    )


@pytest.mark.asyncio
async def test_rejected_leads_spend_nothing_until_they_qualify(monkeypatch):
    env = _env()
    finder = _Finder("hunter", [enrich_person(source_provider="hunter", email="jane@acme.test")])

    def _router(_env):
        router = EnrichmentRouter(env)
        router.finders, router.verifiers = [finder], []
        return router

    monkeypatch.setattr("neocortex.scout.enrichment.router.create_enrichment_router", _router)
    business_id = await _lead(env, 20)
    first = await run_business_enrichment(env, business_id)
    assert finder.inputs == []
    assert WEBSITE_ONLY_NOTE in first["summary"]
    assert (await run_business_enrichment(env, business_id))["skipped"]

    await _score(env, business_id, 90)
    second = await run_business_enrichment(env, business_id)
    assert len(finder.inputs) == 1
    assert second["contacts"][0]["email"] == "jane@acme.test"


@pytest.mark.asyncio
async def test_email_found_later_joins_the_profile_only_contact():
    env = _env()
    business_id = await _lead(env, 90)
    repo = ContactsRepo(Database(env.DB))
    profile = "https://www.linkedin.com/in/janedoe"
    saved = await repo.insert(business_id, full_name="Jane Doe", linkedin_url=profile)
    match = await repo.find_match(business_id, email="jane@acme.test", linkedin_url=profile)
    assert match["id"] == saved["id"]
    assert await repo.find_match(business_id, email="jane@acme.test") is None


@pytest.mark.asyncio
async def test_refused_verifier_is_paused_and_costs_nothing():
    env = _env(ZEROBOUNCE_CAP="1")

    class _BadVerifier:
        name = "zerobounce"
        calls = 0

        def is_configured(self):
            return True

        async def verify_email(self, _email):
            self.calls += 1
            await spend(env, "zerobounce")
            raise ProviderRotateError("no credits", 402)

    router, bad = EnrichmentRouter(env), _BadVerifier()
    router.verifiers = [bad]
    for _ in range(2):
        assert await router.verify_with_rotation("biz", "a@acme.test") == "unknown"
    assert bad.calls == 1
    await spend(env, "zerobounce")


@pytest.mark.asyncio
@pytest.mark.parametrize("targeted", [True, False])
async def test_single_person_lookup_does_not_retire_other_contacts(targeted):
    router = EnrichmentRouter(_env())
    owner = enrich_person(source_provider="web_search", full_name="Jane Doe")
    name = "Jane Doe" if targeted else "John Roe"
    found = enrich_person(source_provider="hunter", full_name=name, email="x@acme.test")
    router.finders = [_Finder("web_search", [owner]), _Finder("hunter", [found])]
    router.verifiers = []
    await router.enrich_business("biz", {"domain": "acme.test"})
    assert router.succeeded == (set() if targeted else {"hunter"})


@pytest.mark.asyncio
async def test_facebook_page_is_not_used_to_look_up_emails(monkeypatch):
    env, finder = _env(), _Finder("hunter")

    def _router(_env):
        router = EnrichmentRouter(env)
        router.finders, router.verifiers = [finder], []
        return router

    monkeypatch.setattr("neocortex.scout.enrichment.router.create_enrichment_router", _router)
    biz = await BusinessesRepo(Database(env.DB)).create(
        name="Acme", domain="facebook.com", website_url="https://www.facebook.com/acme"
    )
    await run_business_enrichment(env, biz["id"])
    assert finder.inputs[0]["domain"] == ""


def test_shared_hosts():
    for host in ("facebook.com", "m.facebook.com", "acme.wixsite.com"):
        assert is_shared_host(host)
    for host in ("fedex.com", "acme.com", "myfacebook.com", ""):
        assert not is_shared_host(host)


def test_two_facebook_pages_are_two_businesses():
    def _dupe(domain):
        old = {"id": "b1", "google_place_id": "", "domain": domain, "phone": "",
               "name": "Acme", "address": "1 Main St"}
        new = {"domain": domain, "name": "Other", "address": "2 Main St"}
        return find_duplicate_business_id(new, [old])

    assert _dupe("facebook.com") == ""
    assert _dupe("acme.wixsite.com") == "b1"
    assert _dupe("acme.test") == "b1"


@pytest.mark.asyncio
async def test_unreadable_site_is_paid_for_once(monkeypatch):
    env, calls = _env(FIRECRAWL_API_KEY="k"), []

    async def _dead(_url):
        return {"pages": [{"path": "/", "status": 0, "html": "", "error": "TLS failure"}]}

    async def _scrape(_env, url):
        calls.append(url)
        return [{"path": "/", "status": 500, "html": "", "error": "HTTP 500"}]

    async def _skip(*_a, **_kw):
        return None

    monkeypatch.setattr(research, "fetch_website", _dead)
    monkeypatch.setattr(research, "_analyze_and_enrich", _skip)
    monkeypatch.setattr("neocortex.scout.firecrawl.fetch_with_firecrawl", _scrape)
    biz = await BusinessesRepo(Database(env.DB)).create(name="Acme", website_url="https://acme.test")
    for _ in range(3):
        assert not (await research.run_business_research(env, biz["id"]))["ok"]
    assert len(calls) == 1
    await research.run_business_research(env, biz["id"], force=True)
    assert len(calls) == 2
