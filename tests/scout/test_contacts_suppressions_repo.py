"""Write-isolation tests for ContactsRepo and SuppressionsRepo."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from scout_fakes import FakeD1, _new_sqlite_conn
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.db.session import Database

_DB_TESTS = Path(__file__).resolve().parents[1] / "db"
if str(_DB_TESTS) not in sys.path:
    sys.path.insert(0, str(_DB_TESTS))

from db_support import JS_NULL, make_d1_binding

_ROOT = Path(__file__).resolve().parents[2]
_VOICE = _ROOT / "infra" / "migrations" / "0005_voice.sql"
_COMPLIANCE = _ROOT / "infra" / "migrations" / "0016_call_compliance.sql"


@pytest.fixture
def d1_worker_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """D1 dialect imports `js` / `pyodide.ffi` at query time."""
    js = types.ModuleType("js")

    class JSON:
        @staticmethod
        def parse(payload: str) -> Any:
            if payload == "null":
                return JS_NULL
            return json.loads(payload)

    js.JSON = JSON
    monkeypatch.setitem(sys.modules, "js", js)

    pyodide = sys.modules.get("pyodide") or types.ModuleType("pyodide")
    ffi = types.ModuleType("pyodide.ffi")

    def run_sync(coro: Any) -> Any:
        try:
            coro.send(None)
        except StopIteration as exc:
            return exc.value
        raise RuntimeError("D1 coroutine did not complete synchronously")

    ffi.run_sync = run_sync
    pyodide.ffi = ffi
    monkeypatch.setitem(sys.modules, "pyodide", pyodide)
    monkeypatch.setitem(sys.modules, "pyodide.ffi", ffi)


@pytest.mark.asyncio
async def test_merge_enriched_leaves_unrelated_contact_untouched():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    contacts = ContactsRepo(db)
    biz = await businesses.create(name="Acme")
    other_biz = await businesses.create(name="Other")
    target = await contacts.insert(
        biz["id"], full_name="Ada", email="ada@example.com", source_provider="fake"
    )
    other = await contacts.insert(
        other_biz["id"],
        full_name="Bea",
        email="bea@example.com",
        source_provider="fake",
        title="Owner",
    )

    merged = await contacts.merge_enriched(
        target, title="CEO", confidence=0.9
    )
    assert merged["full_name"] == "Ada"
    assert merged["title"] == "CEO"
    untouched = (await contacts.list_for_business(other_biz["id"]))[0]
    assert untouched["id"] == other["id"]
    assert untouched["full_name"] == "Bea"
    assert untouched["title"] == "Owner"


@pytest.mark.asyncio
async def test_set_primary_and_delete_leave_other_business_untouched():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    contacts = ContactsRepo(db)
    biz = await businesses.create(name="Acme")
    other_biz = await businesses.create(name="Other")
    first = await contacts.insert(biz["id"], full_name="Ada", source_provider="fake")
    second = await contacts.insert(biz["id"], full_name="Bea", source_provider="fake")
    foreign = await contacts.insert(
        other_biz["id"], full_name="Cy", source_provider="fake", is_primary=True
    )

    await contacts.set_primary(biz["id"], second["id"])
    listed = {row["id"]: row["is_primary"] for row in await contacts.list_for_business(biz["id"])}
    assert listed[second["id"]] == 1
    assert listed[first["id"]] == 0
    foreign_row = (await contacts.list_for_business(other_biz["id"]))[0]
    assert foreign_row["id"] == foreign["id"]
    assert foreign_row["is_primary"] == 1

    await contacts.delete_for_business(biz["id"])
    assert await contacts.list_for_business(biz["id"]) == []
    still = await contacts.list_for_business(other_biz["id"])
    assert len(still) == 1
    assert still[0]["id"] == foreign["id"]


@pytest.mark.asyncio
async def test_mark_stale_except_leaves_seen_and_other_business():
    db = FakeD1()
    businesses = BusinessesRepo(db)
    contacts = ContactsRepo(db)
    biz = await businesses.create(name="Acme")
    other_biz = await businesses.create(name="Other")
    seen = await contacts.insert(biz["id"], full_name="Ada", source_provider="hunter")
    stale = await contacts.insert(biz["id"], full_name="Bea", source_provider="hunter")
    foreign = await contacts.insert(
        other_biz["id"], full_name="Cy", source_provider="hunter"
    )

    await contacts.mark_stale_except(biz["id"], [seen["id"]], sources=["hunter"])
    by_id = {row["id"]: row for row in await contacts.list_for_business(biz["id"])}
    assert by_id[seen["id"]]["stale"] == 0
    assert by_id[stale["id"]]["stale"] == 1
    foreign_row = (await contacts.list_for_business(other_biz["id"]))[0]
    assert foreign_row["id"] == foreign["id"]
    assert foreign_row["stale"] == 0


@pytest.mark.asyncio
async def test_suppressions_add_is_idempotent_and_leaves_other_row():
    conn = _new_sqlite_conn()
    conn.executescript(_VOICE.read_text())
    conn.executescript(_COMPLIANCE.read_text())
    conn.commit()
    repo = SuppressionsRepo(FakeD1(conn))

    first = await repo.add("email", "Ada@Example.com", reason="asked")
    again = await repo.add("email", "ada@example.com", reason="again")
    other = await repo.add("domain", "other.example", reason="manual")

    assert first["value"] == "ada@example.com"
    assert again["id"] == first["id"]
    assert again["reason"] == "asked"
    assert await repo.is_suppressed("email", "ADA@example.com")
    assert await repo.is_suppressed("domain", "other.example")
    assert not await repo.is_suppressed("phone", "ada@example.com")
    assert not await repo.is_suppressed("email", "other.example")
    assert other["value"] == "other.example"
    assert other["id"] != first["id"]


async def _seed_stale_case(*, seen_count: int, sources: list[str]):
    db = Database(make_d1_binding())
    businesses = BusinessesRepo(db)
    contacts = ContactsRepo(db)
    biz = await businesses.create(name="Acme")
    other = await businesses.create(name="Other")
    seen_ids: list[str] = []
    for i in range(seen_count):
        row = await contacts.insert(
            biz["id"],
            full_name=f"Seen {i}",
            email=f"seen{i}@example.com",
            source_provider=sources[0],
        )
        seen_ids.append(row["id"])
    stale = await contacts.insert(
        biz["id"],
        full_name="Stale",
        email="stale@example.com",
        source_provider=sources[0],
    )
    manual = await contacts.insert(
        biz["id"],
        full_name="Manual",
        email="manual@example.com",
        source_provider=sources[0],
    )
    db._binding._conn.execute(
        "UPDATE contacts SET manual_override = 1 WHERE id = ?", (manual["id"],)
    )
    foreign = await contacts.insert(
        other["id"],
        full_name="Foreign",
        email="foreign@example.com",
        source_provider=sources[0],
    )
    return contacts, biz, other, seen_ids, stale, manual, foreign


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sources,seen_count",
    [
        (["hunter"], 95),  # 4 + 1 + 95 = 100, single UPDATE
        (["hunter"], 96),  # 101, must chunk
        (["hunter", "apollo", "snov"], 93),  # 4 + 3 + 93 = 100
        (["hunter", "apollo", "snov"], 94),  # 101, must chunk
    ],
)
async def test_mark_stale_except_respects_d1_bind_limit(
    d1_worker_runtime, sources, seen_count
):
    contacts, biz, other, seen_ids, stale, manual, foreign = await _seed_stale_case(
        seen_count=seen_count, sources=sources
    )
    await contacts.mark_stale_except(biz["id"], seen_ids, sources=sources)

    by_id = {row["id"]: row for row in await contacts.list_for_business(biz["id"])}
    assert by_id[seen_ids[0]]["stale"] == 0
    assert by_id[stale["id"]]["stale"] == 1
    assert by_id[manual["id"]]["stale"] == 0
    foreign_row = (await contacts.list_for_business(other["id"]))[0]
    assert foreign_row["id"] == foreign["id"]
    assert foreign_row["stale"] == 0
