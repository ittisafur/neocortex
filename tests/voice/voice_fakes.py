"""Voice test DB fakes — uniquely named to avoid conftest collision with scout."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_path = Path(__file__).resolve().parent / "conftest.py"
_spec = importlib.util.spec_from_file_location("voice_conftest_impl", _path)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)

FakeD1 = _mod.FakeD1
FakeRawD1Binding = _mod.FakeRawD1Binding
new_sqlite_conn = _mod.new_sqlite_conn
