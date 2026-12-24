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
