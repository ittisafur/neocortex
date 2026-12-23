"""Port of `enrichment-router.test.ts`."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from neocortex.scout.enrichment.provider_throttle import create_memory_kv
from neocortex.scout.enrichment.router import EnrichmentRouter
from neocortex.scout.enrichment.types import ProviderRotateError
from scout_fakes import FakeRawD1Binding


def _mock_env(**overrides: Any) -> SimpleNamespace:
    attrs: dict[str, Any] = {
        "DB": FakeRawD1Binding(),
        "CACHE": create_memory_kv(),
        "APOLLO_API_KEY": "",
        "PDL_API_KEY": "",
        "HUNTER_API_KEY": "",
        "SNOV_CLIENT_ID": "",
        "SNOV_CLIENT_SECRET": "",
        "MY_ADDR_API_SECRET": "",
        "MILLIONVERIFIER_API_KEY": "",
        "ZEROBOUNCE_API_KEY": "",
        "ENRICH_FINDER_RPM": "",
        "ENRICH_FINDER_DAY_CREDITS": "",
        "ENRICH_VERIFIER_RPM": "",
        "ENRICH_VERIFIER_DAY_CREDITS": "",
        "WORKERS_AI_RPM": "",
        "WORKERS_AI_DAY_CREDITS": "",
    }
    attrs.update(overrides)
    return SimpleNamespace(**attrs)


@pytest.mark.asyncio
async def test_skips_finders_without_keys_returns_local(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _mock_env()
    router = EnrichmentRouter(env)
    monkeypatch.setattr(router, "_record_usage", AsyncMock())

    people = await router.enrich_business(
        "biz",
        {
            "domain": "example.com",
            "company_name": "Example Co",
            "titles": ["Owner"],
            "evidence": ["mailto:ops@example.com"],
            "business_phone": "",
        },
    )

    assert any(p.get("email") == "ops@example.com" for p in people)
    assert all(p.get("source_provider") == "website" for p in people)


@pytest.mark.asyncio
async def test_rotates_past_provider_rotate_error(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _mock_env(HUNTER_API_KEY="hunter-key")
    router = EnrichmentRouter(env)
    monkeypatch.setattr(router, "_record_usage", AsyncMock())

    hunter = next(f for f in router.finders if f.name == "hunter")

    async def _boom(_input: dict) -> list:
        raise ProviderRotateError("rate limited", 429)

    hunter.find_people = _boom  # type: ignore[method-assign]

    people = await router.enrich_business(
        "biz",
        {
            "domain": "example.com",
            "company_name": "Example",
            "titles": ["CEO"],
            "evidence": ["Contact us at team@example.com"],
        },
    )

    assert any(p.get("email") == "team@example.com" for p in people)


def test_orders_finders() -> None:
    router = EnrichmentRouter(_mock_env())
    assert [f.name for f in router.finders] == [
        "website",
        "web_search",
        "pdl",
        "hunter",
        "tomba",
        "apollo",
        "snov",
        "treg",
    ]


def test_orders_verifiers() -> None:
    router = EnrichmentRouter(_mock_env())
    assert [v.name for v in router.verifiers] == [
        "verifalia",
        "millionverifier",
        "zerobounce",
        "treg",
        "myaddr",
    ]


@pytest.mark.asyncio
async def test_skips_capped_paid_finders(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _mock_env(HUNTER_API_KEY="hunter-key", ENRICH_FINDER_DAY_CREDITS="1")
    router = EnrichmentRouter(env)
    monkeypatch.setattr(router, "_record_usage", AsyncMock())

    hunter = next(f for f in router.finders if f.name == "hunter")
    hunter_calls = 0

    async def _hunter(_input: dict) -> list:
        nonlocal hunter_calls
        hunter_calls += 1
        return [
            {
                "email": "paid@example.com",
                "source_provider": "hunter",
                "confidence": 0.9,
                "full_name": "",
                "first_name": "",
                "last_name": "",
                "title": "",
                "email_status": "unknown",
                "phone": "",
                "linkedin_url": "",
            }
        ]

    hunter.find_people = _hunter  # type: ignore[method-assign]

    await router.throttle.try_acquire("hunter")

    progress: list[dict] = []

    async def _on_progress(p: dict) -> None:
        progress.append(p)

    people = await router.enrich_business(
        "biz",
        {
            "domain": "example.com",
            "company_name": "Example",
            "titles": ["CEO"],
            "evidence": ["mailto:ops@example.com"],
        },
        on_progress=_on_progress,
    )

    assert hunter_calls == 0
    assert any(p.get("email") == "ops@example.com" for p in people)
    assert any("daily credit cap" in (p.get("detail") or "").lower() for p in progress)


@pytest.mark.asyncio
async def test_marks_cooldown_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _mock_env(HUNTER_API_KEY="hunter-key")
    router = EnrichmentRouter(env)
    monkeypatch.setattr(router, "_record_usage", AsyncMock())

    hunter = next(f for f in router.finders if f.name == "hunter")

    async def _boom(_input: dict) -> list:
        raise ProviderRotateError("rate limited", 429)

    hunter.find_people = _boom  # type: ignore[method-assign]

    await router.enrich_business(
        "biz",
        {
            "domain": "example.com",
            "company_name": "Example",
            "titles": ["CEO"],
            "evidence": ["mailto:ops@example.com"],
        },
    )

    gate = await router.throttle.try_acquire("hunter")
    assert gate["allowed"] is False
    assert gate.get("reason") == "cooldown"
