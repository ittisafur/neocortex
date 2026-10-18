"""Shared test fixtures for `tests/voice/*`.

Mirrors `tests/scout/conftest.py`'s FakeD1 pattern: real in-memory
`sqlite3` with the actual migration SQL applied, plus the same "never
bind None" guard `neocortex.db.d1.D1._prepare` enforces.

Migrations applied: `0001_init.sql` (platform bootstrap — harmless
shared base) + `0005_voice.sql` (every Voice table). `0002_atlas.sql` is
NOT applied: voice tables declare no FK into `company_profiles` (matching
sales-agent, which kept `company_profile_id` as plain TEXT), so Atlas is
not required for these repo tests.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

_MIGRATION_PATHS = (
    _ROOT / "infra" / "migrations" / "0001_init.sql",
    _ROOT / "infra" / "migrations" / "0005_voice.sql",
)


class FakeD1:
    """In-memory stand-in for `neocortex.db.d1.D1`, backed by a real
    `sqlite3` connection with the actual migration SQL applied.
    """

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or _new_sqlite_conn()

    def _assert_no_none(self, sql: str, params: tuple[Any, ...]) -> None:
        for i, value in enumerate(params):
            assert value is not None, (
                f"FakeD1 received None at position {i} for SQL: {sql!r} — "
                "this would raise D1Error against the real D1 binding "
                "(see neocortex.db.d1 module docstring)."
            )

    async def all(self, sql: str, *params: Any) -> list[dict]:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    async def first(self, sql: str, *params: Any) -> dict | None:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    async def run(self, sql: str, *params: Any) -> dict:
        self._assert_no_none(sql, params)
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return {"changes": cur.rowcount, "last_row_id": cur.lastrowid}


def _new_sqlite_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    for path in _MIGRATION_PATHS:
        conn.executescript(path.read_text())
    conn.commit()
    return conn
