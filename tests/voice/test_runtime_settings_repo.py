"""Tests for `RuntimeSettingsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo


@pytest.mark.asyncio
async def test_set_get_upsert_and_list():
    repo = RuntimeSettingsRepo(FakeD1())

    assert await repo.get("persona_name") == ""

    await repo.set("persona_name", "Jake")
    assert await repo.get("persona_name") == "Jake"

    await repo.set("persona_name", "Ada")
    assert await repo.get("persona_name") == "Ada"

    await repo.set_many({"voice": "Puck", "market": "us"})
    rows = await repo.list()
    by_key = {r["key"]: r["value"] for r in rows}
    assert by_key["persona_name"] == "Ada"
    assert by_key["voice"] == "Puck"
    assert by_key["market"] == "us"
