"""Tests for `neocortex.scout.enrichment_service.run_business_enrichment`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeRawD1Binding
from neocortex.db.d1 import D1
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

    async def enrich_business(self, business_id: str, input: dict, on_progress=None):
        self.calls.append((business_id, input))
        return self.people


@pytest.mark.asyncio
async def test_enrichment_requires_domain(monkeypatch):
    env = _FakeEnv()
    db = D1(env.DB)
    biz = await BusinessesRepo(db).create(name="No Domain")

    with pytest.raises(ValueError, match="no domain"):
        await run_business_enrichment(env, biz["id"])


@pytest.mark.asyncio
async def test_enrichment_persists_contacts_and_primary(monkeypatch):
    env = _FakeEnv()
    db = D1(env.DB)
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
    db = D1(env.DB)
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
