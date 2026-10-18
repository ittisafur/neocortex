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
