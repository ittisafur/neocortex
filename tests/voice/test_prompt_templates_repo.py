"""Tests for `PromptTemplatesRepo` against shared FakeD1 (0001 + 0005)."""

from __future__ import annotations

import pytest

from voice_fakes import FakeD1
from neocortex.db.repos.prompt_templates import PromptTemplatesRepo


@pytest.mark.asyncio
async def test_upsert_inserts_then_updates():
    repo = PromptTemplatesRepo(FakeD1())

    assert await repo.get("default") is None

    first = await repo.upsert("default", "hello {company_facts}")
    assert first["body"] == "hello {company_facts}"

    second = await repo.upsert("default", "updated body")
    assert second["body"] == "updated body"
    assert second["id"] == "default"
