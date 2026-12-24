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
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# `neocortex.knowledge.routes` (unlike the pure-stdlib repo modules under
# `neocortex.db.repos`) imports `workers.Response` at module level, and
# `neocortex.knowledge.ingestion` imports `workers.Blob`. The real `workers`
# package (`workers_py` on PyPI) itself imports `js` inside
# `workers/blob.py` — `js` is Pyodide's JS-bridge module and only exists
# inside an actual Workers/Pyodide runtime (`pywrangler dev`/deploy), not
# plain CPython. That `ModuleNotFoundError` is exactly why the rest of this
# repo's test suite (tests/llm, tests/auth) never imports a `*.routes`
# module directly — only the pure-stdlib helpers underneath them.
#
# `test_routes.py`/`test_ingestion.py` want to exercise `handle()`'s
# dispatch logic and `neocortex.knowledge.ingestion` directly, so install a
# minimal fake `workers` module here — scoped to this test package only,
# mirroring `tests/jobs/conftest.py` — providing just the `Response`/`Blob`
# surface those modules need. If a real `workers` import already succeeded
# (e.g. this ever runs inside a Pyodide-backed test runner), both blocks
# below no-op (via the `hasattr` guards).
#
# NOTE: when the FULL suite runs together, `tests/jobs/conftest.py` (a
# sibling test package's conftest, which may get collected first) installs
# its OWN fake `workers` module into `sys.modules` first — one with
# `Response` but no `Blob`, since nothing under `tests/jobs` needs it. So
# this can't gate solely on `"workers" not in sys.modules` (that
# already-installed fake would short-circuit this block, and
# `ingestion.py`'s `from workers import Blob` would then fail only when
# the FULL suite runs, not when `tests/knowledge` runs in isolation —
# exactly the failure mode this comment exists to prevent). Instead:
# install our own fake only if nothing is there yet, then separately patch
# `Blob` onto whatever ended up in `sys.modules["workers"]` if it's
# missing.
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

if not hasattr(sys.modules["workers"], "Blob"):

    class _FakeBlob:
        """Stand-in for `workers.Blob` (`workers/blob.py`) — just enough
        surface (`content_type`, construction from raw bytes) for
        `neocortex.knowledge.ingestion.extract_text` to build one and pass
        it to a fake `env.AI.toMarkdown` in tests. The real class also
        exposes `.bytes()`/`.text()`, but nothing in `ingestion.py` calls
        those on a `Blob` *it* constructed (only on one returned from a
        fake R2 `.blob()` call, which tests provide their own fake for —
        see `test_ingestion.py`)."""

        def __init__(self, blob_parts, content_type: str | None = None, **_kwargs) -> None:
            self.blob_parts = blob_parts
            self.content_type = content_type

    sys.modules["workers"].Blob = _FakeBlob
