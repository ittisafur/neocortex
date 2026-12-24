"""Make `src/` importable for `tests/db/*` and stub the Worker JS runtime."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


@pytest.fixture(autouse=True)
def d1_worker_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install the `js` / `pyodide.ffi` stubs the D1 dialect imports at query time."""
    from db_support import JS_NULL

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
