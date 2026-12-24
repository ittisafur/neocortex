"""ORM writes for runtime_settings, prompt_templates, and error_logs."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.prompt_templates import PromptTemplatesRepo
from neocortex.db.repos.runtime_settings import RuntimeSettingsRepo
from neocortex.db.session import Database

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_support_spec = importlib.util.spec_from_file_location(
    "neocortex_test_db_support_owned_repos", _SUPPORT_PATH
)
_support = importlib.util.module_from_spec(_support_spec)
assert _support_spec.loader is not None
_support_spec.loader.exec_module(_support)


@pytest.fixture
def d1_worker_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    js = types.ModuleType("js")

    class JSON:
        @staticmethod
        def parse(payload: str) -> Any:
            if payload == "null":
                return _support.JS_NULL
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


def _db() -> Database:
    return Database(_support.make_engine())


def _db_with_conn():
    engine = _support.make_engine()
    return Database(engine), engine._sqlite_conn


@pytest.mark.asyncio
async def test_runtime_settings_upsert_leaves_unrelated_key():
    repo = RuntimeSettingsRepo(_db())
    await repo.set("keep", "one")
    await repo.set("edit", "old")
    await repo.set("edit", "new")
    assert await repo.get("edit") == "new"
    assert await repo.get("keep") == "one"


@pytest.mark.asyncio
async def test_prompt_templates_upsert_leaves_unrelated_row():
    repo = PromptTemplatesRepo(_db())
    await repo.upsert("keep", "original")
    await repo.upsert("edit", "first")
    updated = await repo.upsert("edit", "second")
    assert updated["body"] == "second"
    kept = await repo.get("keep")
    assert kept is not None
    assert kept["body"] == "original"


@pytest.mark.asyncio
async def test_prompt_templates_upsert_updates_updated_at():
    db, conn = _db_with_conn()
    repo = PromptTemplatesRepo(db)
    await repo.upsert("default", "one")
    conn.execute(
        "UPDATE prompt_templates SET updated_at = ? WHERE id = ?",
        ("2020-01-01T00:00:00+00:00", "default"),
    )
    second = await repo.upsert("default", "two")
    assert second["body"] == "two"
    assert second["updated_at"] != "2020-01-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_error_logs_list_newest_first():
    repo = ErrorLogsRepo(_db())
    older = await repo.create(source="a", message="old")
    newer = await repo.create(source="b", message="new")
    listed = await repo.list()
    assert [row["id"] for row in listed[:2]] == [newer["id"], older["id"]]


@pytest.mark.asyncio
async def test_owned_repos_work_on_d1_dialect(d1_worker_runtime):
    binding = _support.make_d1_binding()
    assert not hasattr(binding, "sqlalchemy_engine")
    db = Database(binding)
    settings = RuntimeSettingsRepo(db)
    await settings.set("voice", "cedar")
    assert await settings.get("voice") == "cedar"
    prompts = PromptTemplatesRepo(db)
    stored = await prompts.upsert("default", "hello")
    assert stored["body"] == "hello"
    logs = ErrorLogsRepo(db)
    created = await logs.create(source="agent", message="boom")
    assert created["message"] == "boom"


@pytest.mark.asyncio
async def test_error_logs_create_leaves_unrelated_row():
    repo = ErrorLogsRepo(_db())
    first = await repo.create(source="a", message="one")
    second = await repo.create(source="b", message="two")
    listed = await repo.list()
    ids = {row["id"] for row in listed}
    assert first["id"] in ids
    assert second["id"] in ids
    assert first["message"] == "one"
