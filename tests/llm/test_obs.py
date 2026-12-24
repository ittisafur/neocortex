"""Smoke tests for structured observability helpers."""

from __future__ import annotations

import json

from neocortex.obs import log_error, log_event


def test_log_event_prints_json(capsys):
    log_event("request", method="GET", path="/api/health", status=200)
    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload == {
        "event": "request",
        "method": "GET",
        "path": "/api/health",
        "status": 200,
    }


def test_log_error_prints_json_to_stderr(capsys):
    log_error("request_failed", ValueError("boom"), path="/api/x")
    err = capsys.readouterr().err.strip()
    payload = json.loads(err)
    assert payload["event"] == "request_failed"
    assert payload["error"] == "boom"
    assert payload["error_type"] == "ValueError"
    assert payload["path"] == "/api/x"


def test_log_error_sqlalchemy_uses_orig_not_sql(capsys):
    from sqlalchemy.exc import OperationalError

    err = OperationalError("SELECT secret FROM users", {}, Exception("no such table: users"))
    log_error("request_failed", err, path="/api/x")
    logged = capsys.readouterr().err
    payload = json.loads(logged.strip())
    assert payload["error"] == "no such table: users"
    assert "SELECT secret" not in logged
    assert "SELECT secret" not in payload["error"]
