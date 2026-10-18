"""Thin async wrapper over the Cloudflare D1 binding.

Confirmed Python Worker D1 API (developers.cloudflare.com/d1/worker-api):

    stmt = env.DB.prepare(sql).bind(*params)
    result = await stmt.run()     # -> D1Result: .success, .meta, .results
    row = await stmt.first()      # -> first row or None

`result.results` / `row` are Pyodide JsProxy objects wrapping plain JS
objects, not native Python dicts. We convert with `.to_py()` where present
so callers always get plain dict/list/primitives, and so this module can be
unit tested with a plain-Python fake that skips the JsProxy step entirely.

STRICT RULE for every module in this package: do not import anything heavy
(`httpx`, etc.) at module level. Only stdlib at import time — this file and
everything that imports it is on the Worker's cold-start critical path, and
Pyodide gives the whole Worker a 1-second startup CPU budget to parse +
execute all top-level code. FastAPI/Starlette+Pydantic both blew this budget
when measured against this account's Workers Paid plan (1.1–1.6s); do not
reintroduce them here without re-measuring with `pywrangler deploy`.
"""

from __future__ import annotations

from typing import Any


class D1Error(Exception):
    """Raised when D1 reports `success: false` on a statement."""


# KNOWN BUG (workers-py 1.17.8 + D1, confirmed live 2026-10-18):
# `env.DB` is wrapped by workers.rpc._BindingWrapper, which converts Python
# `None` to `pyodide.ffi.jsnull` before calling the native `.bind()` method
# (see workers/rpc.py:python_to_rpc). That *should* produce a real JS
# `null`, which D1 documents as supported ("null -> NULL"). In practice,
# calling `D1PreparedStatement.bind(..., None, ...)` through this path
# throws `D1_TYPE_ERROR: Type 'undefined' not supported for value
# 'undefined'` at the native boundary — the jsnull sentinel is not
# surviving the FFI call cleanly for this specific binding method.
#
# Until this is fixed upstream, NEVER pass Python `None` into `.bind()`
# params in this codebase. `all`/`first`/`run` below raise loudly if you
# try, so the bug surfaces as a clear Python exception at the call site
# instead of a cryptic Workers-runtime 500.


def _to_py(value: Any) -> Any:
    """Unwrap a Pyodide JsProxy to plain Python, no-op otherwise."""
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        return to_py()
    return value


class D1:
    """Wraps one D1 binding (e.g. `env.DB`)."""

    def __init__(self, binding: Any) -> None:
        self._db = binding

    def _prepare(self, sql: str, params: tuple[Any, ...]):
        for i, value in enumerate(params):
            if value is None:
                raise D1Error(
                    f"D1.bind() received None at position {i} for SQL: {sql!r}. "
                    "Binding None/null triggers a D1_TYPE_ERROR under the "
                    "current workers-py + D1 FFI path (see the module "
                    "docstring above D1Error). Pass a concrete default "
                    "instead (e.g. '' for TEXT, 0 for INTEGER)."
                )
        stmt = self._db.prepare(sql)
        if params:
            stmt = stmt.bind(*params)
        return stmt

    async def all(self, sql: str, *params: Any) -> list[dict]:
        """Run a SELECT and return every row as a plain dict."""
        stmt = self._prepare(sql, params)
        result = await stmt.run()
        if not getattr(result, "success", True):
            raise D1Error(f"D1 query failed: {sql}")
        rows = _to_py(getattr(result, "results", None)) or []
        return [dict(row) for row in rows]

    async def first(self, sql: str, *params: Any) -> dict | None:
        """Run a SELECT and return the first row as a dict, or None."""
        stmt = self._prepare(sql, params)
        row = await stmt.first()
        row = _to_py(row)
        return dict(row) if row else None

    async def run(self, sql: str, *params: Any) -> dict:
        """Run an INSERT/UPDATE/DELETE. Returns {changes, last_row_id}."""
        stmt = self._prepare(sql, params)
        result = await stmt.run()
        if not getattr(result, "success", True):
            raise D1Error(f"D1 statement failed: {sql}")
        meta = _to_py(getattr(result, "meta", None)) or {}
        if isinstance(meta, dict):
            return {
                "changes": meta.get("changes", 0),
                "last_row_id": meta.get("last_row_id"),
            }
        return {
            "changes": getattr(meta, "changes", 0),
            "last_row_id": getattr(meta, "last_row_id", None),
        }

    async def exec_batch(self, statements: list[tuple[str, tuple]]) -> None:
        """Run several non-SELECT statements. Not a D1 transaction — D1 has
        no explicit BEGIN/COMMIT over the binding API; this just runs them
        in order and raises on the first failure."""
        for sql, params in statements:
            await self.run(sql, *params)
