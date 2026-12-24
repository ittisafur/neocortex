"""Structured logging helpers for Workers Logs / Traces.

Workers Logs indexes JSON object fields. Prefer `log_event({...})` over
string concatenation so dashboard queries can filter on keys.

Keep this module stdlib-only — it sits on the request path.
"""

from __future__ import annotations

import json
from typing import Any


def log_event(event: str, **fields: Any) -> None:
    """Emit one structured log line (searchable in Workers Observability)."""
    payload: dict[str, Any] = {"event": event}
    for key, value in fields.items():
        if value is None:
            continue
        payload[key] = value
    print(json.dumps(payload, default=str))


def error_text(err: BaseException) -> str:
    """Safe exception text: SQLAlchemy DBAPI errors use `exc.orig`, never SQL."""
    module = type(err).__module__ or ""
    orig = getattr(err, "orig", None)
    if orig is not None and module.startswith("sqlalchemy"):
        return str(orig)
    return str(err)


def log_error(event: str, err: BaseException, **fields: Any) -> None:
    """Emit an error-severity structured log (console.error → error level)."""
    payload: dict[str, Any] = {
        "event": event,
        "error": error_text(err),
        "error_type": type(err).__name__,
    }
    for key, value in fields.items():
        if value is None:
            continue
        payload[key] = value
    # Prefer stderr-style so Workers Logs marks severity as error when possible.
    try:
        import sys

        print(json.dumps(payload, default=str), file=sys.stderr)
    except Exception:
        print(json.dumps(payload, default=str))
