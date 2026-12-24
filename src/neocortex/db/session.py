"""SQLAlchemy session factory for D1 / sqlite test engines.

The ORM is synchronous (Workers have no greenlet). `commit()` / `rollback()`
are no-ops on D1: every statement is permanent as soon as it runs.

Importing this module must work in plain CPython — no `js` / `pyodide`.
The D1 dialect is imported here so the first request does not pay for it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.util import LRUCache
from sqlalchemy_cloudflare_d1 import SyncWorkerConnection, create_engine_from_binding

from neocortex.db.d1 import D1

# Dialect and compiled SQL only. Holds no D1 binding.
_TEMPLATE = create_engine_from_binding(None)
_COMPILED = LRUCache(500)


def _engine_for(binding: Any) -> Engine:
    """One engine per Database, sharing the binding-free dialect and SQL cache."""
    return Engine(
        StaticPool(lambda: SyncWorkerConnection(binding)),
        _TEMPLATE.dialect,
        _TEMPLATE.url,
        hide_parameters=True,
        execution_options={"compiled_cache": _COMPILED},
    )


def row_to_dict(obj: Any) -> dict[str, Any]:
    """Return a plain `{column: value}` dict for a mapped instance."""
    mapper = sa_inspect(obj).mapper
    return {attr.key: getattr(obj, attr.key) for attr in mapper.column_attrs}


def as_database(db: Any) -> Database:
    """Accept `Database`, a D1 wrapper, an Engine, or a raw binding.

    Callers still pass `D1(env.DB)` until later tasks switch them over.
    """
    if isinstance(db, Database):
        return db
    if isinstance(db, D1):
        return Database(db._db)
    return Database(db)


class Database:
    """One engine per instance. Never cache a binding or engine globally."""

    def __init__(self, binding: Any) -> None:
        self._binding = binding
        if isinstance(binding, Engine):
            self._engine = binding
            self._d1_binding = None
        else:
            engine = getattr(binding, "sqlalchemy_engine", None)
            if isinstance(engine, Engine):
                self._engine = engine
                self._d1_binding = binding
            else:
                self._engine = _engine_for(binding)
                self._d1_binding = binding
        self._session_factory = sessionmaker(
            bind=self._engine, expire_on_commit=False, class_=Session
        )
        self._legacy_d1: D1 | None = None

    @contextmanager
    def session(self) -> Iterator[Session]:
        sess = self._session_factory()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    def _legacy(self) -> D1:
        # Temporary: remaining repos still speak the raw D1 async API.
        if self._d1_binding is None:
            raise RuntimeError(
                "Database.all/first/run/exec_batch need a D1 binding; "
                "this Database was built from a bare Engine"
            )
        if self._legacy_d1 is None:
            self._legacy_d1 = D1(self._d1_binding)
        return self._legacy_d1

    async def all(self, sql: str, *params: Any) -> list[dict]:
        """Temporary: delegate to D1 so half-converted callers keep working."""
        return await self._legacy().all(sql, *params)

    async def first(self, sql: str, *params: Any) -> dict | None:
        """Temporary: delegate to D1 so half-converted callers keep working."""
        return await self._legacy().first(sql, *params)

    async def run(self, sql: str, *params: Any) -> dict:
        """Temporary: delegate to D1 so half-converted callers keep working."""
        return await self._legacy().run(sql, *params)

    async def exec_batch(self, statements: list[tuple[str, tuple]]) -> None:
        """Temporary: delegate to D1 so half-converted callers keep working."""
        await self._legacy().exec_batch(statements)
