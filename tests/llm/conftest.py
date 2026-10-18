"""Make `src/` importable for `tests/llm/*` without touching `pyproject.toml`.

`neocortex` is `package = false` in `pyproject.toml` (uv) and nothing else in
the repo currently puts `src/` on `sys.path` for pytest (no root conftest.py,
no `[tool.pytest.ini_options] pythonpath` entry). Scoped to this directory
only — flag to the integrator: folding this into a root conftest.py or a
`pythonpath = ["src"]` entry in `pyproject.toml` would let it cover every
future test package, not just this one.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
