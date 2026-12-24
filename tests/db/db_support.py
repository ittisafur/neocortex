"""SQLite engines and D1-binding fakes for ORM tests.

`make_engine()` applies every migration, matching production schema.
The engine is AUTOCOMMIT so sqlite mimics D1's missing rollback.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

_MIGRATIONS = Path(__file__).resolve().parents[2] / "infra" / "migrations"

# Sentinel returned by the js.JSON.parse("null") stub; D1 maps it to SQL NULL.
JS_NULL = object()


def apply_migrations(conn: sqlite3.Connection) -> None:
    for path in sorted(_MIGRATIONS.glob("*.sql")):
        conn.executescript(path.read_text())


def engine_from_connection(sqlite3_conn: sqlite3.Connection) -> Engine:
    """Wrap an existing sqlite3 connection as an AUTOCOMMIT Engine."""
    sqlite3_conn.execute("PRAGMA foreign_keys = ON")
    sqlite3_conn.isolation_level = None

    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3_conn,
        poolclass=StaticPool,
        isolation_level="AUTOCOMMIT",
        hide_parameters=True,
    )
    # D1 has no implicit RETURNING; without this, tests pass where D1 raises.
    engine.dialect.insert_returning = False
    engine.dialect.update_returning = False
    engine.dialect.delete_returning = False
    engine.dialect.use_insertmanyvalues = False
    engine._sqlite_conn = sqlite3_conn  # type: ignore[attr-defined]
    return engine


def make_engine() -> Engine:
    """In-memory sqlite with all migrations applied, AUTOCOMMIT, FK on."""
    conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    apply_migrations(conn)
    return engine_from_connection(conn)


def _is_primitive(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool, bytes))


class _Stmt:
    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_Stmt":
        self._params = params
        return self

    def _execute(self) -> sqlite3.Cursor:
        return self._conn.execute(self._sql, self._params)

    async def run(self) -> Any:
        cur = self._execute()
        is_select = self._sql.lstrip().upper().startswith("SELECT")
        results = [dict(row) for row in cur.fetchall()] if is_select else []

        class _Result:
            success = True
            meta = {"changes": cur.rowcount, "last_row_id": cur.lastrowid}

        result = _Result()
        result.results = results
        return result

    async def first(self) -> dict | None:
        cur = self._execute()
        row = cur.fetchone()
        return dict(row) if row is not None else None


class SqliteD1Binding:
    """Raw D1 binding over sqlite, usable as `env.DB` by `D1` and `Database`."""

    def __init__(self, engine: Engine) -> None:
        conn = getattr(engine, "_sqlite_conn", None)
        if conn is None:
            raise TypeError("make_binding() needs an engine produced by this module")
        if conn.row_factory is None:
            conn.row_factory = sqlite3.Row
        self._conn = conn
        self.sqlalchemy_engine = engine

    def prepare(self, sql: str) -> _Stmt:
        return _Stmt(self._conn, sql)


def make_binding(engine: Engine) -> SqliteD1Binding:
    """Object usable as `env.DB` by both `Database(...)` and legacy `D1(...)`."""
    return SqliteD1Binding(engine)


class _D1Stmt:
    """D1 prepared-statement fake for the sqlalchemy-cloudflare-d1 dialect."""

    def __init__(self, conn: sqlite3.Connection, sql: str) -> None:
        self._conn = conn
        self._sql = sql
        self._params: tuple[Any, ...] = ()

    def bind(self, *params: Any) -> "_D1Stmt":
        if len(params) > 100:
            raise Exception("D1_ERROR: too many bound parameters")
        converted: list[Any] = []
        for value in params:
            if value is None:
                raise Exception("D1_TYPE_ERROR: Type 'undefined' not supported")
            if value is JS_NULL:
                converted.append(None)
                continue
            if not _is_primitive(value):
                raise Exception(f"D1_TYPE_ERROR: unsupported type {type(value)!r}")
            converted.append(value)
        self._params = tuple(converted)
        return self

    def _execute(self) -> sqlite3.Cursor:
        try:
            return self._conn.execute(self._sql, self._params)
        except sqlite3.Error as exc:
            raise Exception(f"D1_ERROR: {exc}") from exc

    async def all(self) -> dict[str, Any]:
        cur = self._execute()
        results = [dict(row) for row in cur.fetchall()]
        return {
            "success": True,
            "results": results,
            "meta": {"changes": cur.rowcount, "last_row_id": cur.lastrowid},
        }

    async def raw(self, _opts: Any = None) -> list[Any]:
        cur = self._execute()
        columns = [desc[0] for desc in cur.description] if cur.description else []
        rows = [list(row) for row in cur.fetchall()]
        return [columns, *rows]

    async def run(self) -> Any:
        return await self.all()

    async def first(self) -> dict | None:
        cur = self._execute()
        row = cur.fetchone()
        return dict(row) if row is not None else None


class D1DialectBinding:
    """Migrated sqlite behind the D1 Worker binding surface.

    No `sqlalchemy_engine` attribute: `Database` must take the production
    dialect path (`create_engine` / shared D1 dialect).
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        if conn.row_factory is None:
            conn.row_factory = sqlite3.Row
        self._conn = conn

    def prepare(self, sql: str) -> _D1Stmt:
        return _D1Stmt(self._conn, sql)


def make_d1_binding(engine: Engine | None = None) -> D1DialectBinding:
    """D1 binding over migrated sqlite, without `sqlalchemy_engine`."""
    if engine is None:
        engine = make_engine()
    conn = getattr(engine, "_sqlite_conn", None)
    if conn is None:
        raise TypeError("make_d1_binding() needs an engine produced by this module")
    return D1DialectBinding(conn)


class SqliteTableMap:
    """Dict-like view of a sqlite table keyed by primary key, for legacy tests."""

    def __init__(self, conn: sqlite3.Connection, table: str, pk: str = "id") -> None:
        self._conn = conn
        self._table = table
        self._pk = pk

    def _row(self, key: str) -> dict | None:
        cur = self._conn.execute(
            f"SELECT * FROM {self._table} WHERE {self._pk} = ?", (key,)
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def __getitem__(self, key: str) -> dict:
        row = self._row(key)
        if row is None:
            raise KeyError(key)
        return row

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and self._row(key) is not None

    def __eq__(self, other: object) -> bool:
        if other == {}:
            n = self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0]
            return n == 0
        return NotImplemented

    def __len__(self) -> int:
        return int(self._conn.execute(f"SELECT COUNT(*) FROM {self._table}").fetchone()[0])


def load_support():
    """Return this module — used by other test packages via importlib."""
    return __import__(__name__)
