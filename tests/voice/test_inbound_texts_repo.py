"""Tests for `InboundTextsRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.inbound_texts import InboundTextsRepo


@pytest.mark.asyncio
async def test_create_dedupes_within_window_and_lists():
    repo = InboundTextsRepo(FakeD1())

    first = await repo.create(
        from_number="+1555", to_number="+1800", body="stop"
    )
    assert first["inserted"] is True

    second = await repo.create(
        from_number="+1555", to_number="+1800", body="stop"
    )
    assert second["inserted"] is False
    assert second["id"] == first["id"]

    listed = await repo.list(phone="+1555")
    assert len(listed) == 1
    assert listed[0]["provider"] == "zadarma"


@pytest.mark.asyncio
async def test_create_leaves_unrelated_row_untouched():
    repo = InboundTextsRepo(FakeD1())
    first = await repo.create(from_number="+1555", to_number="+1800", body="one")
    second = await repo.create(from_number="+1666", to_number="+1800", body="two")
    again = await repo.create(from_number="+1555", to_number="+1800", body="one")
    assert again["inserted"] is False
    assert again["id"] == first["id"]
    rows = await repo.list()
    by_id = {row["id"]: row for row in rows}
    assert by_id[second["id"]]["body"] == "two"
    assert by_id[second["id"]]["from_number"] == "+1666"
