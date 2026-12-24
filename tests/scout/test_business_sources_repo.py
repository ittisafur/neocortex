"""Tests for `neocortex.db.repos.business_sources.BusinessSourcesRepo`
against the shared `FakeD1` in `tests/scout/conftest.py`."""

from __future__ import annotations

import pytest

from scout_fakes import FakeD1
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.business_sources import BusinessSourcesRepo


@pytest.mark.asyncio
async def test_upsert_inserts_a_new_row_when_none_exists():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz = await businesses.create(name="Acme")

    await sources.upsert(
        business_id=biz["id"], provider="google_places", provider_record_id="place_123"
    )

    rows = await sources.list_for_business(biz["id"])
    assert len(rows) == 1
    assert rows[0]["provider"] == "google_places"
    assert rows[0]["provider_record_id"] == "place_123"
    # raw_reference defaults to provider_record_id when not given.
    assert rows[0]["raw_reference"] == "place_123"
    assert rows[0]["first_seen_at"] == rows[0]["last_seen_at"]


@pytest.mark.asyncio
async def test_upsert_defaults_raw_reference_to_provider_record_id_only_when_blank():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz = await businesses.create(name="Acme")

    await sources.upsert(
        business_id=biz["id"],
        provider="google_places",
        provider_record_id="place_123",
        raw_reference="places/place_123",
    )

    rows = await sources.list_for_business(biz["id"])
    assert rows[0]["raw_reference"] == "places/place_123"


@pytest.mark.asyncio
async def test_upsert_updates_existing_row_for_same_provider_and_record_id():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz_a = await businesses.create(name="A")
    biz_b = await businesses.create(name="B")

    await sources.upsert(business_id=biz_a["id"], provider="google_places", provider_record_id="place_123")
    first_seen = (await sources.list_for_business(biz_a["id"]))[0]["first_seen_at"]

    # Re-attaching the same (provider, provider_record_id) to a different
    # business re-points the existing row rather than inserting a second one.
    await sources.upsert(business_id=biz_b["id"], provider="google_places", provider_record_id="place_123")

    assert await sources.list_for_business(biz_a["id"]) == []
    rows_b = await sources.list_for_business(biz_b["id"])
    assert len(rows_b) == 1
    assert rows_b[0]["business_id"] == biz_b["id"]
    # first_seen_at is preserved across the update; only last_seen_at moves.
    assert rows_b[0]["first_seen_at"] == first_seen


@pytest.mark.asyncio
async def test_upsert_leaves_an_unrelated_source_row_untouched():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz_a = await businesses.create(name="A")
    biz_b = await businesses.create(name="B")
    await sources.upsert(
        business_id=biz_a["id"], provider="google_places", provider_record_id="place_a"
    )
    await sources.upsert(
        business_id=biz_b["id"], provider="google_places", provider_record_id="place_b"
    )

    await sources.upsert(
        business_id=biz_b["id"],
        provider="google_places",
        provider_record_id="place_a",
        raw_reference="moved",
    )

    other = await sources.list_for_business(biz_b["id"])
    kept = [row for row in other if row["provider_record_id"] == "place_b"]
    assert len(kept) == 1
    assert kept[0]["business_id"] == biz_b["id"]
    assert kept[0]["raw_reference"] == "place_b"


@pytest.mark.asyncio
async def test_list_for_business_returns_empty_for_unknown_business():
    sources = BusinessSourcesRepo(FakeD1())
    assert await sources.list_for_business("does-not-exist") == []


@pytest.mark.asyncio
async def test_different_providers_with_same_record_id_are_distinct_rows():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz = await businesses.create(name="Acme")

    await sources.upsert(business_id=biz["id"], provider="google_places", provider_record_id="123")
    await sources.upsert(business_id=biz["id"], provider="hunter", provider_record_id="123")

    rows = await sources.list_for_business(biz["id"])
    assert len(rows) == 2
    assert {r["provider"] for r in rows} == {"google_places", "hunter"}


@pytest.mark.asyncio
async def test_old_apollo_and_snov_source_names_still_list():
    # Dropped finders may still be named on rows saved before they were removed.
    db = FakeD1()
    businesses = BusinessesRepo(db)
    sources = BusinessSourcesRepo(db)
    biz = await businesses.create(name="Acme")

    await sources.upsert(business_id=biz["id"], provider="apollo", provider_record_id="org_1")
    await sources.upsert(business_id=biz["id"], provider="snov", provider_record_id="sn_1")

    rows = await sources.list_for_business(biz["id"])
    assert {r["provider"] for r in rows} == {"apollo", "snov"}
