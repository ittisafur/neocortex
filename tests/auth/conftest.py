"""Bootstrap `src/` and a minimal fake `workers.Response` for auth route/middleware tests."""

from __future__ import annotations

import sys
import types
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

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
