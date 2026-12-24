"""Shared test fixtures for `tests/voice/*`.

Mirrors `tests/scout/conftest.py`'s FakeD1 pattern: real in-memory
`sqlite3` with the actual migration SQL applied, plus the same "never
bind None" guard `neocortex.db.d1.D1._prepare` enforces.

Migrations applied: `0001_init.sql` (platform bootstrap — harmless
shared base) + `0005_voice.sql` (every Voice table). `0002_atlas.sql` is
NOT applied by default: voice tables declare no FK into `company_profiles`
(matching sales-agent, which kept `company_profile_id` as plain TEXT), so
Atlas is not required for repo tests. Route tests that hit ProfilesRepo
can apply 0002 via `new_sqlite_conn(include_atlas=True)`.
"""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
import types
from pathlib import Path
from typing import Any

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location("neocortex_test_db_support_voice", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)

_ROOT = Path(__file__).resolve().parents[2]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

_MIGRATION_0001 = _ROOT / "infra" / "migrations" / "0001_init.sql"
_MIGRATION_0002 = _ROOT / "infra" / "migrations" / "0002_atlas.sql"
_MIGRATION_0005 = _ROOT / "infra" / "migrations" / "0005_voice.sql"
_MIGRATION_0013 = _ROOT / "infra" / "migrations" / "0013_profile_kind.sql"
_MIGRATION_0016 = _ROOT / "infra" / "migrations" / "0016_call_compliance.sql"
# Voice fixtures lack campaigns; apply users half of 0007 only.
_RBAC_USERS_SQL = "ALTER TABLE users ADD COLUMN expires_at TEXT NOT NULL DEFAULT '';"

# Minimal fake `workers` so `neocortex.voice.*.py` can import Response
# outside Pyodide (same pattern as tests/jobs + tests/knowledge).
if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        fake_workers = types.ModuleType("workers")

        class _FakeResponse:
            def __init__(
                self, body: str = "", status: int = 200, headers: dict | None = None
            ) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        fake_workers.Response = _FakeResponse
        sys.modules["workers"] = fake_workers

if not hasattr(sys.modules["workers"], "Response"):

    class _FakeResponse:
        def __init__(
            self, body: str = "", status: int = 200, headers: dict | None = None
        ) -> None:
            self.body = body
            self.status = status
            self.headers = headers or {}

    sys.modules["workers"].Response = _FakeResponse

# `dispatch.py` / enrichment-style modules do `from workers import fetch`.
if not hasattr(sys.modules["workers"], "fetch"):

    class _DefaultFetchResponse:
        def __init__(self) -> None:
            self.status = 200
            self.headers = {"content-type": "application/json"}

        async def text(self) -> str:
            return "{}"

        async def json(self) -> dict:
            return {}

    async def _default_fetch(url: str, **kwargs: Any) -> _DefaultFetchResponse:
        return _DefaultFetchResponse()

    sys.modules["workers"].fetch = _default_fetch


class FakeD1:
    """In-memory stand-in for `neocortex.db.d1.D1`, backed by a real
    `sqlite3` connection with the actual migration SQL applied.
    """

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or new_sqlite_conn()
        self.sqlalchemy_engine = _support.engine_from_connection(self._conn)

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


def new_sqlite_conn(*, include_atlas: bool = False) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    paths = [_MIGRATION_0001]
    if include_atlas:
        paths.extend((_MIGRATION_0002, _MIGRATION_0013))
    paths.append(_MIGRATION_0005)
    paths.append(_MIGRATION_0016)
    for path in paths:
        conn.executescript(path.read_text())
    conn.executescript(_RBAC_USERS_SQL)
    conn.commit()
    return conn


# Back-compat alias used by older voice repo tests.
_new_sqlite_conn = new_sqlite_conn


class _FakeD1Result:
    def __init__(self, cur: sqlite3.Cursor) -> None:
        self.success = True
        self.results: list[dict] = []
        self.meta = {"changes": cur.rowcount, "last_row_id": cur.lastrowid}


class _FakeD1Stmt:
    """Raw-binding-level stand-in for one `env.DB.prepare(sql)` call."""

    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_FakeD1Stmt":
        self._params = params
        return self

    async def run(self) -> _FakeD1Result:
        cur = self._conn.execute(self._sql, self._params)
        self._conn.commit()
        result = _FakeD1Result(cur)
        if self._sql.strip().upper().startswith("SELECT"):
            result.results = [dict(row) for row in cur.fetchall()]
        return result

    async def first(self) -> dict | None:
        cur = self._conn.execute(self._sql, self._params)
        row = cur.fetchone()
        return dict(row) if row is not None else None


class FakeRawD1Binding:
    """Raw-binding-level stand-in for `env.DB` (NOT the `D1` wrapper).

    Use as `env.DB` in route tests so `Database(env.DB)` exercises the real
    wrapper's None-guard / prepare-bind surface.
    """

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or new_sqlite_conn()
        self.sqlalchemy_engine = _support.engine_from_connection(self._conn)

    def prepare(self, sql: str) -> _FakeD1Stmt:
        return _FakeD1Stmt(self._conn, sql)
