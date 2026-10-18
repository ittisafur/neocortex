"""Port of `provider-throttle.test.ts`."""

from __future__ import annotations

import pytest

from neocortex.scout.enrichment.provider_throttle import (
    ProviderThrottle,
    create_memory_kv,
    skip_reason_detail,
)


def _throttle(**overrides: str) -> ProviderThrottle:
    env = type(
        "Env",
        (),
        {
            "ENRICH_FINDER_RPM": "2",
            "ENRICH_FINDER_DAY_CREDITS": "3",
            "ENRICH_VERIFIER_RPM": "5",
            "ENRICH_VERIFIER_DAY_CREDITS": "10",
            "WORKERS_AI_RPM": "1",
            "WORKERS_AI_DAY_CREDITS": "2",
            **overrides,
        },
    )()
    return ProviderThrottle(create_memory_kv(), env)


@pytest.mark.asyncio
async def test_allows_free_website_without_counting() -> None:
    t = _throttle(ENRICH_FINDER_DAY_CREDITS="1")
    for _ in range(5):
        decision = await t.try_acquire("website")
        assert decision["allowed"] is True


@pytest.mark.asyncio
async def test_enforces_rpm_for_paid_finders() -> None:
    t = _throttle(ENRICH_FINDER_RPM="2", ENRICH_FINDER_DAY_CREDITS="100")
    assert (await t.try_acquire("hunter"))["allowed"] is True
    assert (await t.try_acquire("hunter"))["allowed"] is True
    denied = await t.try_acquire("hunter")
    assert denied["allowed"] is False
    assert denied["reason"] == "rpm"  # type: ignore[typeddict-item]
    assert denied["detail"] == skip_reason_detail("hunter", "rpm")  # type: ignore[typeddict-item]


@pytest.mark.asyncio
async def test_enforces_daily_credit_cap() -> None:
    t = _throttle(ENRICH_FINDER_RPM="100", ENRICH_FINDER_DAY_CREDITS="2")
    assert (await t.try_acquire("apollo"))["allowed"] is True
    assert (await t.try_acquire("apollo"))["allowed"] is True
    denied = await t.try_acquire("apollo")
    assert denied["allowed"] is False
    assert denied["reason"] == "daily_cap"  # type: ignore[typeddict-item]


@pytest.mark.asyncio
async def test_blocks_during_cooldown_after_429() -> None:
    t = _throttle(ENRICH_FINDER_RPM="100", ENRICH_FINDER_DAY_CREDITS="100")
    await t.mark_cooldown("snov", 60)
    denied = await t.try_acquire("snov")
    assert denied["allowed"] is False
    assert denied["reason"] == "cooldown"  # type: ignore[typeddict-item]


@pytest.mark.asyncio
async def test_gates_workers_ai_separately() -> None:
    t = _throttle(WORKERS_AI_RPM="1", WORKERS_AI_DAY_CREDITS="1")
    assert (await t.try_acquire("workers_ai"))["allowed"] is True
    denied = await t.try_acquire("workers_ai")
    assert denied["allowed"] is False
