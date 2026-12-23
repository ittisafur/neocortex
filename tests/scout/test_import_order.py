"""Each module must import on its own. The Worker loads them lazily, in
whatever order requests need, so a circular import only fails in production."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
_SCOUT = _SRC / "neocortex" / "scout"
_MODULES = sorted(
    ".".join(p.relative_to(_SRC).with_suffix("").parts)
    for p in _SCOUT.rglob("*.py")
    if p.name != "__init__.py"
)
_CODE = """
import importlib, os, sys, types
sys.path.insert(0, sys.argv[1])
workers = types.ModuleType("workers")
workers.fetch = workers.Response = workers.Blob = object
sys.modules["workers"] = workers
failed = []
for name in sys.argv[2:]:
    pid = os.fork()
    if pid == 0:
        try:
            importlib.import_module(name)
        except BaseException as exc:
            print(name, type(exc).__name__, exc, flush=True)
            os._exit(1)
        os._exit(0)
    if os.waitpid(pid, 0)[1]:
        failed.append(name)
sys.exit(1 if failed else 0)
"""


def test_every_scout_module_imports_first():
    run = subprocess.run(
        [sys.executable, "-c", _CODE, str(_SRC), *_MODULES],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + run.stderr
