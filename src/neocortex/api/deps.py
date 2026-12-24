"""Shared FastAPI dependencies: env, D1, and auth wrappers."""

from __future__ import annotations

import json
from typing import Annotated, Any
from urllib.parse import parse_qs, parse_qsl

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, BeforeValidator, ValidationError

from neocortex.api.errors import (
    ApiError,
    ErrorStyle,
    _load_json_body,
    style_for_request,
)
from neocortex.auth.middleware import (
    machine_auth_ok,
    require_admin_session,
    require_session_user,
)
from neocortex.auth.roles import is_superadmin
from neocortex.db.d1 import D1
from neocortex.settings import Settings
from neocortex.voice.auth import require_agent_auth


def get_env(request: Request) -> Any:
    return request.scope["env"]


def get_settings(request: Request) -> Settings:
    """Settings for this request. Rebuilt from `env`; not cached across requests."""
    cached = getattr(request.state, "_worker_settings", None)
    if isinstance(cached, Settings):
        return cached
    settings = Settings.from_env(get_env(request))
    request.state._worker_settings = settings
    return settings


async def get_db(request: Request) -> D1:
    """One D1 wrapper per request, matching today's `D1(env.DB)`."""
    return D1(get_env(request).DB)


def query_param(request: Request, name: str) -> str:
    """First query value for `name`, matching `parse_qs(...)[0]`."""
    values = parse_qs(request.url.query).get(name)
    return values[0] if values else ""


def int_query_param(request: Request, name: str, default: int) -> int:
    raw = query_param(request, name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def query_int(default: int) -> Any:
    """Integer query type that falls back to `default` on a bad value."""

    def convert(value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    return Annotated[int, BeforeValidator(convert)]


def json_body(model: type[BaseModel], *, style: ErrorStyle | None = None) -> Any:
    """Load and validate JSON in dependency order, after earlier checks."""

    async def load(request: Request) -> BaseModel:
        await _load_json_body(request, style or style_for_request(request))
        try:
            return model.model_validate(request._json)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc

    load.json_body_model = model  # type: ignore[attr-defined]
    return Depends(load)


def query_model(model: type[BaseModel]) -> Any:
    """Validate query values: first non-blank occurrence of each name."""

    async def load(request: Request) -> BaseModel:
        first: dict[str, str] = {}
        for key, value in parse_qsl(request.url.query, keep_blank_values=False):
            first.setdefault(key, value)
        try:
            return model.model_validate(first)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc

    return Depends(load)


async def _workers_response_payload(response: Any) -> dict[str, Any]:
    body = getattr(response, "body", None)
    if isinstance(body, str):
        raw = body
    elif isinstance(body, (bytes, bytearray)):
        raw = bytes(body).decode("utf-8")
    else:
        text = getattr(response, "text", None)
        raw = await text() if callable(text) else ""
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {"error": str(data)}


async def _raise_if_denied(response: Any) -> None:
    if response is None:
        return
    raise ApiError(int(response.status), await _workers_response_payload(response))


async def require_operator(request: Request) -> None:
    if getattr(request.state, "_auth_operator", False):
        return
    await session_user(request)
    request.state._auth_operator = True


async def require_admin(request: Request) -> dict[str, Any]:
    cached = getattr(request.state, "_auth_admin", None)
    if cached is not None:
        return cached
    user, denied = await require_admin_session(request, get_env(request))
    await _raise_if_denied(denied)
    request.state._auth_admin = user
    return user or {}


async def require_machine(request: Request) -> None:
    if getattr(request.state, "_auth_machine", False):
        return
    if not machine_auth_ok(request, get_env(request)):
        raise ApiError(401, style_for_request(request).body_for("unauthorized"))
    request.state._auth_machine = True


async def require_agent(request: Request) -> None:
    if getattr(request.state, "_auth_agent", False):
        return
    denied = require_agent_auth(request, get_env(request))
    await _raise_if_denied(denied)
    request.state._auth_agent = True


async def session_user(request: Request) -> dict[str, Any] | None:
    """Desk session user, or `None` for a machine token."""
    cached = getattr(request.state, "_session_user", False)
    if cached is not False:
        return cached
    user, denied = await require_session_user(request, get_env(request))
    await _raise_if_denied(denied)
    request.state._session_user = user
    return user


async def viewer_scope(request: Request) -> tuple[str | None, bool]:
    cached = getattr(request.state, "_viewer_scope", None)
    if cached is not None:
        return cached
    user = await session_user(request)
    scope = (None, True)
    if user is not None:
        user_id = str(user.get("id") or "") or None
        scope = (user_id, is_superadmin(user.get("role")))
    request.state._viewer_scope = scope
    return scope
