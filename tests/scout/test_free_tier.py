"""Free-allowance caps: `neocortex.scout.free_tier`."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from neocortex.db.session import Database
from neocortex.scout.free_tier import (
    FREE_TIERS,
    FreeTierExhausted,
    cap_for,
    is_configured,
    period_start,
    spend,
    void_rejected,
)
from scout_fakes import FakeRawD1Binding


def _env(**attrs):
    return SimpleNamespace(DB=FakeRawD1Binding(), **attrs)


@pytest.mark.asyncio
async def test_stops_at_the_cap_and_books_nothing_more():
    env = _env(HUNTER_CAP="3")
    await spend(env, "hunter", 2)
    with pytest.raises(FreeTierExhausted):
        await spend(env, "hunter", 2)
    await spend(env, "hunter", 1)
    with pytest.raises(FreeTierExhausted):
        await spend(env, "hunter", 1)


@pytest.mark.asyncio
async def test_providers_do_not_share_a_cap():
    env = _env(HUNTER_CAP="1", TOMBA_CAP="1")
    await spend(env, "hunter")
    await spend(env, "tomba")


@pytest.mark.asyncio
async def test_dollar_caps_survive_float_rounding():
    env = _env(TREG_CAP="0.3")
    for _ in range(3):
        await spend(env, "treg", 0.1)
    with pytest.raises(FreeTierExhausted):
        await spend(env, "treg", 0.1)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,resets", [("hunter", True), ("serper", False)])
async def test_last_months_use_only_counts_for_one_time_credit(provider, resets):
    env = _env(**{f"{provider.upper()}_CAP": "1"})
    await spend(env, provider)
    env.DB._conn.execute(
        "UPDATE provider_usage SET created_at = ?", ("2020-01-31T23:59:59+00:00",)
    )
    if resets:
        await spend(env, provider)
    else:
        with pytest.raises(FreeTierExhausted):
            await spend(env, provider)


@pytest.mark.asyncio
async def test_other_usage_rows_do_not_count():
    env = _env(HUNTER_CAP="1")
    env.DB._conn.execute(
        "INSERT INTO provider_usage (id, provider, operation, credits_used, created_at) "
        "VALUES ('x', 'hunter', 'findPeople', 99, ?)",
        (datetime.now(timezone.utc).isoformat(),),
    )
    await spend(env, "hunter")


@pytest.mark.parametrize("raw,cap", [("", 50), ("abc", 50), ("-1", 50), ("nan", 50), ("0", 0), ("500", 500)])
def test_cap_override(raw, cap):
    assert cap_for(SimpleNamespace(HUNTER_CAP=raw), "hunter") == cap


def test_periods():
    now = datetime(2026, 3, 9, tzinfo=timezone.utc)
    assert period_start("verifalia", now) == "2026-03-09"
    assert period_start("hunter", now) == "2026-03"
    assert period_start("treg", now) == ""


def test_example_value_is_not_a_key():
    assert not is_configured(SimpleNamespace(EXA_API_KEY="replace-me"), "exa")
    assert is_configured(SimpleNamespace(EXA_API_KEY="k"), "exa")
    assert {t.period for t in FREE_TIERS.values()} == {"day", "month", "once"}


@pytest.mark.asyncio
async def test_voiding_removes_only_this_tasks_last_request():
    env = _env(HUNTER_CAP="3")
    refused = asyncio.Event()

    async def other_run():
        await spend(env, "hunter")
        refused.set()

    await spend(env, "hunter")  # answered and charged
    await spend(env, "hunter")  # refused
    await asyncio.create_task(other_run())
    await refused.wait()
    await void_rejected(env, "hunter")
    await void_rejected(env, "hunter")  # nothing left to void
    row = env.DB._conn.execute("SELECT SUM(credits_used) AS n FROM provider_usage").fetchone()
    assert row["n"] == 2
