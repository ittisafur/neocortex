"""Tests for `neocortex.scout.enrichment_service.run_business_enrichment`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeRawD1Binding
from neocortex.db.session import Database
from neocortex.db.repos.business_enrichment import BusinessEnrichmentRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.scout.enrichment_service import run_business_enrichment


class _FakeEnv:
    def __init__(self) -> None:
        self.DB = FakeRawD1Binding()


class _StubRouter:
    def __init__(self, people: list[dict]) -> None:
        self.people = people
        self.calls: list[tuple] = []
        self.succeeded = {"website", "fake", *(p.get("source_provider") or "" for p in people)}

    async def enrich_business(self, business_id: str, input: dict, on_progress=None):
        self.calls.append((business_id, input))
        return self.people


@pytest.mark.asyncio
async def test_enrichment_requires_domain(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(name="No Domain")

    with pytest.raises(ValueError, match="no domain"):
        await run_business_enrichment(env, biz["id"])


@pytest.mark.asyncio
async def test_enrichment_persists_contacts_and_primary(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.example", website_url="https://acme.example"
    )

    router = _StubRouter(
        [
            {
                "full_name": "No Signal",
                "email": "",
                "phone": "",
                "source_provider": "fake",
                "confidence": 0.1,
            },
            {
                "full_name": "Ada Owner",
                "first_name": "Ada",
                "last_name": "Owner",
                "title": "Owner",
                "email": "Ada@Acme.Example",
                "email_status": "valid",
                "phone": "555-0100",
                "linkedin_url": "",
                "source_provider": "fake",
                "confidence": 0.9,
            },
            {
                "full_name": "Bob",
                "email": "bob@acme.example",
                "email_status": "unknown",
                "phone": "",
                "source_provider": "fake",
                "confidence": 0.5,
            },
        ]
    )
    import neocortex.scout.enrichment.router as router_mod

    monkeypatch.setattr(router_mod, "create_enrichment_router", lambda env: router)

    result = await run_business_enrichment(env, biz["id"])
    assert result["ok"] is True
    assert result["skipped"] is False
    assert len(result["contacts"]) == 2

    contacts = await ContactsRepo(db).list_for_business(biz["id"])
    primary = [c for c in contacts if c["is_primary"]]
    assert len(primary) == 1
    assert primary[0]["email"] == "ada@acme.example"

    enrichment = await BusinessEnrichmentRepo(db).get_by_business_id(biz["id"])
    assert enrichment["enrich_status"] == "completed"
    assert enrichment["contacts_found"] == 2

    refreshed = await BusinessesRepo(db).get(biz["id"])
    assert refreshed["lifecycle_status"] == "contact_found"


@pytest.mark.asyncio
async def test_enrichment_ttl_skip(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.example", website_url="https://acme.example"
    )
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    await BusinessEnrichmentRepo(db).upsert(
        biz["id"],
        enrich_status="completed",
        contacts_found=1,
        summary="fresh",
        enriched_at=now,
        updated_at=now,
    )

    called = {"n": 0}

    class _Boom:
        async def enrich_business(self, *a, **k):
            called["n"] += 1
            raise AssertionError("should not call router when fresh")

    import neocortex.scout.enrichment.router as router_mod

    monkeypatch.setattr(router_mod, "create_enrichment_router", lambda env: _Boom())

    result = await run_business_enrichment(env, biz["id"], force=False)
    assert result["skipped"] is True
    assert result["reason"] == "fresh_cache"
    assert called["n"] == 0


def _person(email: str, name: str, **extra) -> dict:
    return {
        "full_name": name,
        "email": email,
        "email_status": extra.pop("email_status", "unknown"),
        "source_provider": extra.pop("source_provider", "fake"),
        "confidence": extra.pop("confidence", 0.5),
        **extra,
    }


async def _enrich_with(monkeypatch, env, biz_id: str, people: list[dict]):
    import neocortex.scout.enrichment.router as router_mod

    monkeypatch.setattr(
        router_mod, "create_enrichment_router", lambda env: _StubRouter(people)
    )
    return await run_business_enrichment(env, biz_id, force=True)


@pytest.mark.asyncio
async def test_reenrich_merges_instead_of_wiping(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.example", website_url="https://acme.example"
    )
    repo = ContactsRepo(db)

    await _enrich_with(
        monkeypatch,
        env,
        biz["id"],
        [
            _person("ada@acme.example", "Ada Owner", email_status="valid", confidence=0.9),
            _person("bob@acme.example", "Bob"),
        ],
    )
    first = {c["email"]: c for c in await repo.list_for_business(biz["id"])}

    # Second run: Ada returns with a weaker, unverified result + a new phone;
    # Bob is missing; Cy is new.
    result = await _enrich_with(
        monkeypatch,
        env,
        biz["id"],
        [
            _person("ada@acme.example", "Ada Owner", phone="555-0100", confidence=0.4),
            _person("cy@acme.example", "Cy"),
        ],
    )
    rows = {c["email"]: c for c in await repo.list_for_business(biz["id"])}

    assert set(rows) == {"ada@acme.example", "bob@acme.example", "cy@acme.example"}
    ada = rows["ada@acme.example"]
    assert ada["id"] == first["ada@acme.example"]["id"]  # same row, not recreated
    assert ada["email_status"] == "valid"  # not downgraded by an unknown result
    assert ada["confidence"] == 0.9  # weaker result does not overwrite
    assert ada["phone"] == "555-0100"  # blank field filled
    assert rows["bob@acme.example"]["stale"] == 1  # not returned -> stale, kept
    assert rows["cy@acme.example"]["stale"] == 0
    assert result["enrichment"]["contacts_found"] == 2  # stale rows not counted
    assert [c["email"] for c in await repo.list_for_business(biz["id"])][-1] == "bob@acme.example"


@pytest.mark.asyncio
async def test_reenrich_never_touches_manual_override(monkeypatch):
    env = _FakeEnv()
    db = Database(env.DB)
    biz = await BusinessesRepo(db).create(
        name="Acme", domain="acme.example", website_url="https://acme.example"
    )
    repo = ContactsRepo(db)
    await _enrich_with(
        monkeypatch, env, biz["id"], [_person("ada@acme.example", "Ada Owner")]
    )
    row = (await repo.list_for_business(biz["id"]))[0]
    env.DB._conn.execute(
        "UPDATE contacts SET full_name = ?, title = ?, manual_override = 1, "
        "is_primary = 1 WHERE id = ?",
        ("Ada Edited", "Chairwoman", row["id"]),
    )

    await _enrich_with(
        monkeypatch,
        env,
        biz["id"],
        [
            _person("ada@acme.example", "Ada Owner", title="Owner", confidence=0.99),
            _person("bob@acme.example", "Bob"),
        ],
    )
    rows = {c["email"]: c for c in await repo.list_for_business(biz["id"])}
    assert rows["ada@acme.example"]["full_name"] == "Ada Edited"
    assert rows["ada@acme.example"]["title"] == "Chairwoman"
    assert rows["ada@acme.example"]["is_primary"] == 1  # manual primary kept
    assert rows["bob@acme.example"]["is_primary"] == 0

    # A manual contact the provider no longer returns is not marked stale.
    await _enrich_with(
        monkeypatch, env, biz["id"], [_person("bob@acme.example", "Bob")]
    )
    rows = {c["email"]: c for c in await repo.list_for_business(biz["id"])}
    assert rows["ada@acme.example"]["stale"] == 0


async def _reenrich(monkeypatch, env, business_id, people, succeeded):
    import neocortex.scout.enrichment.router as router_mod

    router = _StubRouter(people)
    router.succeeded = succeeded
    monkeypatch.setattr(router_mod, "create_enrichment_router", lambda env: router)
    return await run_business_enrichment(env, business_id, force=True)


@pytest.mark.asyncio
async def test_provider_outage_keeps_its_earlier_contacts(monkeypatch):
    env = _FakeEnv()
    biz = await BusinessesRepo(Database(env.DB)).create(name="A", domain="a.test")
    ada = {"email": "ada@a.test", "source_provider": "hunter", "confidence": 0.9}
    await _reenrich(monkeypatch, env, biz["id"], [ada], {"website", "hunter"})

    down = await _reenrich(monkeypatch, env, biz["id"], [], {"website"})
    assert [c["email"] for c in down["contacts"]] == ["ada@a.test"]

    gone = await _reenrich(monkeypatch, env, biz["id"], [], {"website", "hunter"})
    assert gone["contacts"] == []


@pytest.mark.asyncio
async def test_verification_counts_even_from_a_weaker_source(monkeypatch):
    env = _FakeEnv()
    biz = await BusinessesRepo(Database(env.DB)).create(name="A", domain="a.test")
    strong = {"email": "ada@a.test", "source_provider": "hunter", "confidence": 0.9}
    weak = {
        "email": "ada@a.test",
        "source_provider": "website",
        "confidence": 0.55,
        "email_status": "valid",
    }
    await _reenrich(monkeypatch, env, biz["id"], [strong], {"hunter"})
    result = await _reenrich(monkeypatch, env, biz["id"], [weak], {"website"})
    assert result["contacts"][0]["email_status"] == "valid"
    assert result["contacts"][0]["source_provider"] == "hunter"
