"""Make `src/` importable for `tests/api/*`. `support` fakes `workers` if needed."""

from __future__ import annotations

import sys
from pathlib import Path

_API_TESTS = Path(__file__).resolve().parent
if str(_API_TESTS) not in sys.path:
    sys.path.insert(0, str(_API_TESTS))

import support  # noqa: E402, F401
