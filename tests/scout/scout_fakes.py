"""Scout test DB fakes — uniquely named so collecting tests/scout + tests/voice
together does not collide on `from conftest import ...` / `from fakes import ...`.
"""
from __future__ import annotations

# Import from the scout conftest module by path so we never resolve the wrong package.
import importlib.util
from pathlib import Path

_path = Path(__file__).resolve().parent / "conftest.py"
_spec = importlib.util.spec_from_file_location("scout_conftest_impl", _path)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)

FakeD1 = _mod.FakeD1
FakeRawD1Binding = _mod.FakeRawD1Binding
_new_sqlite_conn = _mod._new_sqlite_conn
