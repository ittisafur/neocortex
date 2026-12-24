"""Owned voice repos on the production D1 dialect path."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import pytest

_SUPPORT_PATH = Path(__file__).resolve().parents[1] / "db" / "db_support.py"
_spec = importlib.util.spec_from_file_location("neocortex_test_db_support_voice_d1", _SUPPORT_PATH)
_support = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_support)

from neocortex.db.repos.appointments import AppointmentsRepo
from neocortex.db.repos.call_logs import CallLogsRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.inbound_texts import InboundTextsRepo
from neocortex.db.repos.latency_metrics import LatencyMetricsRepo
from neocortex.db.repos.recordings import RecordingsRepo


@pytest.fixture(autouse=True)
def _pyodide_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install the `js` / `pyodide.ffi` stubs the D1 dialect imports at query time."""
    import json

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


def _binding():
    return _support.make_d1_binding()


@pytest.mark.asyncio
async def test_call_tasks_repo_on_d1_dialect():
    repo = CallTasksRepo(_binding())
    created = await repo.create(phone="+1555", company_profile_id="p1")
    other = await repo.create(phone="+1666", company_profile_id="p1")
    claimed = await repo.claim_for_dial(created["id"])
    assert claimed is not None
    assert claimed["status"] == "dialing"
    assert await repo.update_if_editable(created["id"], phone="+1999") is None
    untouched = await repo.get(other["id"])
    assert untouched is not None
    assert untouched["status"] == "queued"
    assert untouched["phone"] == "+1666"


@pytest.mark.asyncio
async def test_call_logs_repo_on_d1_dialect():
    repo = CallLogsRepo(_binding())
    created = await repo.create(phone_number="+1555", room="room-a", outcome="")
    other = await repo.create(phone_number="+1666", room="room-b", outcome="")
    await repo.set_outcome(created["id"], outcome="booked", reason="ok")
    assert (await repo.get(created["id"]))["outcome"] == "booked"
    assert (await repo.get(other["id"]))["outcome"] == ""


@pytest.mark.asyncio
async def test_recordings_repo_on_d1_dialect():
    repo = RecordingsRepo(_binding())
    created = await repo.create(room="call-1", kind="mix", r2_key="calls/call-1/mix.wav")
    assert (await repo.get(created["id"]))["r2_key"] == "calls/call-1/mix.wav"


@pytest.mark.asyncio
async def test_appointments_repo_on_d1_dialect():
    repo = AppointmentsRepo(_binding())
    created = await repo.create(
        name="Pat", phone="+1555", date="2026-10-20", time="10:00", service="visit"
    )
    assert (await repo.get(created["id"]))["name"] == "Pat"
    assert await repo.check_slot("2026-10-20", "10:00") is False


@pytest.mark.asyncio
async def test_inbound_texts_repo_on_d1_dialect():
    repo = InboundTextsRepo(_binding())
    saved = await repo.create(from_number="+1555", to_number="+1666", body="hi")
    assert saved["inserted"] is True
    assert (await repo.get(saved["id"]))["body"] == "hi"


@pytest.mark.asyncio
async def test_latency_metrics_repo_on_d1_dialect():
    repo = LatencyMetricsRepo(_binding())
    created = await repo.create(type="turn", reply_gap_ms=12.5)
    assert created["type"] == "turn"
    assert created["reply_gap_ms"] == 12.5
