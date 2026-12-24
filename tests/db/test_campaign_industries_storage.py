"""Campaign industry mapping against the migrated schema."""

from __future__ import annotations

import json

import pytest

from db_support import make_d1_binding, make_engine
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.session import Database


@pytest.mark.asyncio
async def test_repo_maps_old_and_multi_niche_campaigns():
    engine = make_engine()
    db = Database(make_d1_binding(engine))
    repo = CampaignsRepo(db)

    one = await repo.create(
        name="One",
        industry="plumbing",
        geography={"country": "US"},
        filters={"max_results": 10},
    )
    assert one["industries"] == ["plumbing"]
    assert one["industry"] == "plumbing"
    assert "industries" not in one["filters"]

    several = await repo.create(
        name="Several",
        industry="Dentist, Med spa",
        geography={"country": "US"},
        filters={"max_results": 10, "industries": ["Dentist", "Med spa"]},
    )
    assert several["industries"] == ["Dentist", "Med spa"]
    assert several["industry"] == "Dentist, Med spa"
    assert "industries" not in several["filters"]

    raw = engine.raw_connection()
    try:
        row = raw.execute(
            "SELECT industry, filters_json FROM campaigns WHERE id = ?",
            (several["id"],),
        ).fetchone()
    finally:
        raw.close()
    assert row[0] == "Dentist, Med spa"
    assert json.loads(row[1])["industries"] == ["Dentist", "Med spa"]
