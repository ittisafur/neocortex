"""Shared Pydantic bases and Annotated types for data entering the Worker.

HTTP bodies use `StrictInput`. Third-party, LLM and DB JSON use `TolerantModel`.
Types here are only the coercions that knowledge, scout and voice already share.
Models and TypeAdapters are created at import so they land in the Worker snapshot.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, TypeAdapter, ValidationError

from neocortex.voice.phone import to_e164


class StrictInput(BaseModel):
    """HTTP request model: strict types, unknown fields ignored as today."""

    model_config = ConfigDict(strict=True, extra="ignore")


class TolerantModel(BaseModel):
    """Third-party, LLM and DB JSON: extra keys ignored, coercion allowed."""

    model_config = ConfigDict(extra="ignore")


def _trim_str(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    return value


def _e164_phone(value: Any) -> str:
    parsed = to_e164(value)
    if not parsed["ok"]:
        raise ValueError(parsed["error"])
    return parsed["phone"]


def _coerce_int(value: Any) -> Any:
    """`int(raw)` as scout/voice query params do; leave failures for Pydantic."""
    if isinstance(value, bool):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _drop_non_dicts(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


# Trim: knowledge search/ingestion, scout geography/ICP names, voice subjects/ids.
TrimmedStr = Annotated[str, BeforeValidator(_trim_str)]
# E.164: voice call/SMS paths and scout compliance (`to_e164`).
E164Phone = Annotated[str, BeforeValidator(_e164_phone)]
# Integer coercion: scout and voice `_int_query` / `int(...)`.
CoercedInt = Annotated[int, BeforeValidator(_coerce_int)]
# Drop bad list items: knowledge Vectorize matches, scout provider rows, voice services.
DictList = Annotated[list[dict[str, Any]], BeforeValidator(_drop_non_dicts)]


def load_json_column(model_or_adapter: Any, text: Any, default: Any) -> Any:
    """Parse a JSON TEXT column. Never raises; returns `default` on any failure."""
    try:
        if text is None:
            return default
        if isinstance(text, (bytes, bytearray)):
            raw = bytes(text).decode("utf-8")
        elif isinstance(text, str):
            raw = text
        else:
            return default
        if raw == "":
            return default
        parsed = json.loads(raw)
        if isinstance(model_or_adapter, TypeAdapter):
            return model_or_adapter.validate_python(parsed)
        if isinstance(model_or_adapter, type) and issubclass(model_or_adapter, BaseModel):
            return model_or_adapter.model_validate(parsed)
        return default
    except (TypeError, ValueError, ValidationError, json.JSONDecodeError):
        return default
    except Exception:
        return default
