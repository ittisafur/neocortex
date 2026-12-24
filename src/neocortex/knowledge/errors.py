"""Error text for stored, logged, returned, and re-wrapped knowledge failures."""

from __future__ import annotations

from sqlalchemy.exc import DBAPIError


def error_text(exc: BaseException) -> str:
    """`str(exc.orig)` for database errors, else `str(exc)`. Never the SQL."""
    if isinstance(exc, DBAPIError):
        return str(exc.orig)
    return str(exc)
