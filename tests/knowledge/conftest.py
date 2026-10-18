"""Make `src/` importable for `tests/knowledge/*` without touching
`pyproject.toml`.

`neocortex` is `package = false` in `pyproject.toml` (uv) and nothing else in
the repo currently puts `src/` on `sys.path` for pytest (no root conftest.py,
no `[tool.pytest.ini_options] pythonpath` entry). Scoped to this directory
only — flag to the integrator: folding this into a root conftest.py or a
`pythonpath = ["src"]` entry in `pyproject.toml` would let it cover every
future test package, not just this one.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

# `neocortex.knowledge.routes` (unlike the pure-stdlib repo modules under
# `neocortex.db.repos`) imports `workers.Response` at module level. The real
# `workers` package (`workers_py` on PyPI) itself imports `js` inside
# `workers/blob.py` — `js` is Pyodide's JS-bridge module and only exists
# inside an actual Workers/Pyodide runtime (`pywrangler dev`/deploy), not
# plain CPython. That `ModuleNotFoundError` is exactly why the rest of this
# repo's test suite (tests/llm, tests/auth) never imports a `*.routes`
# module directly — only the pure-stdlib helpers underneath them.
#
# `test_routes.py` wants to exercise `handle()`'s dispatch logic directly,
# so install a minimal fake `workers` module here — scoped to this test
# package only, mirroring `tests/jobs/conftest.py` — providing just the
# `Response` shape `neocortex.knowledge.routes` needs. If a real `workers`
# import already succeeded (e.g. this ever runs inside a Pyodide-backed test
# runner), leave it alone.
if "workers" not in sys.modules:
    try:
        import workers  # noqa: F401
    except ModuleNotFoundError:
        fake_workers = types.ModuleType("workers")

        class _FakeResponse:
            """Stand-in for `workers.Response` — just enough surface
            (`body`/`status`/`headers`) for tests to assert against."""

            def __init__(self, body: str = "", status: int = 200, headers: dict | None = None) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        fake_workers.Response = _FakeResponse
        sys.modules["workers"] = fake_workers
