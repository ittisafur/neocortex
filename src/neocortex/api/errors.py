"""API errors and per-router validation / JSON body shapes."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, params
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.responses import Response

from neocortex.api.responses import json_response
from neocortex.obs import log_error

ErrorShape = Literal["error", "ok_error", "detail"]
NonObjectRule = Literal["empty", "invalid"]
ValidationMapper = Callable[[Request, RequestValidationError], tuple[int, str | dict]]


class ApiError(Exception):
    """HTTP error with the exact status and JSON body a client should see."""

    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status = status
        self.body = body
        super().__init__(str(body))


@dataclass(frozen=True)
class ErrorStyle:
    """How one feature router reports invalid JSON and validation failures.

    `shape` is the domain body: `error`, `ok:false`+`error`, or `detail`.
    """

    shape: ErrorShape = "error"
    invalid_json_message: str = "invalid json body"
    invalid_json_status: int = 400
    invalid_json_as_empty: bool = False
    non_object: NonObjectRule = "empty"
    validation_status: int = 400
    validation_message: str | None = None
    validation_mapper: ValidationMapper | None = None

    def body_for(self, message: str) -> dict[str, Any]:
        if self.shape == "ok_error":
            return {"ok": False, "error": message}
        if self.shape == "detail":
            return {"detail": message}
        return {"error": message}


DEFAULT_ERROR_STYLE = ErrorStyle()


def not_found_body(path: str) -> dict[str, str]:
    return {"error": "not found", "path": path}


def style_for_request(request: Request) -> ErrorStyle:
    stored = getattr(request.state, "error_style", None)
    if isinstance(stored, ErrorStyle):
        return stored
    route = request.scope.get("route")
    style = getattr(route, "error_style", None)
    if isinstance(style, ErrorStyle):
        return style
    return DEFAULT_ERROR_STYLE


def _is_json_invalid(exc: RequestValidationError) -> bool:
    return any(err.get("type") == "json_invalid" for err in exc.errors())


def _validation_result(
    request: Request, style: ErrorStyle, exc: RequestValidationError
) -> tuple[int, dict[str, Any]]:
    if style.validation_mapper is not None:
        status, payload = style.validation_mapper(request, exc)
        if isinstance(payload, dict):
            return status, payload
        return status, style.body_for(str(payload))
    if style.validation_message is not None:
        return style.validation_status, style.body_for(style.validation_message)
    errors = exc.errors()
    if errors:
        err = errors[0]
        if err.get("type") in ("value_error", "assertion_error"):
            ctx = err.get("ctx") or {}
            if "error" in ctx:
                return style.validation_status, style.body_for(str(ctx["error"]))
        return style.validation_status, style.body_for("invalid request")
    return style.validation_status, style.body_for("invalid request")


async def api_error_handler(_request: Request, exc: ApiError) -> Response:
    return json_response(exc.body, status=exc.status)


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> Response:
    style = style_for_request(request)
    if _is_json_invalid(exc):
        return json_response(
            style.body_for(style.invalid_json_message),
            status=style.invalid_json_status,
        )
    status, body = _validation_result(request, style, exc)
    return json_response(body, status=status)


async def http_error_handler(request: Request, exc: HTTPException) -> Response:
    if exc.status_code in (404, 405):
        path = request.url.path
        request.scope["handler"] = "api_404"
        headers = dict(exc.headers or {})
        if path.startswith("/webhooks/"):
            headers["x-neocortex-unmatched"] = "1"
            request.scope["skip_request_log"] = True
        return json_response(not_found_body(path), status=404, headers=headers)
    return await http_exception_handler(request, exc)


async def unhandled_error_handler(request: Request, exc: Exception) -> Response:
    # A failed write after the response has started is a client disconnect,
    # not a handler crash.
    if not request.scope.get("response_started"):
        log_error(
            "request_failed",
            exc,
            method=request.method,
            path=request.url.path,
            handler=request.scope.get("handler", "dispatch"),
        )
    raise exc


async def _load_json_body(request: Request, style: ErrorStyle) -> None:
    """Parse JSON the way today's `json.loads(await request.text())` does."""
    text = (await request.body()).decode("utf-8", "replace").removeprefix("\ufeff")
    try:
        data = json.loads(text)
    except ValueError:
        if not style.invalid_json_as_empty:
            raise ApiError(
                style.invalid_json_status, style.body_for(style.invalid_json_message)
            ) from None
        data = {}
    if not isinstance(data, dict):
        if style.non_object == "invalid":
            raise ApiError(
                style.invalid_json_status, style.body_for(style.invalid_json_message)
            ) from None
        data = {}
    request._json = data
    request._body = text.encode("utf-8", "replace") or b"{}"
    request.scope["headers"] = [
        (k, v) for k, v in request.scope["headers"] if k != b"content-type"
    ] + [(b"content-type", b"application/json")]
    request.__dict__.pop("_headers", None)
    request.state.error_style = style


def _json_body_model(endpoint: Callable[..., Any]) -> Any:
    defaults = getattr(endpoint, "__defaults__", None) or ()
    kwdefaults = getattr(endpoint, "__kwdefaults__", None) or {}
    for value in list(defaults) + list(kwdefaults.values()):
        dependency = getattr(value, "dependency", None)
        model = getattr(dependency, "json_body_model", None)
        if model is not None:
            return model
        model = getattr(value, "json_body_model", None)
        if model is not None:
            return model
    return None


def _inline_schema_defs(node: Any, defs: dict[str, Any]) -> Any:
    """Replace `#/$defs/...` refs with a copy of the named definition."""
    if isinstance(node, list):
        return [_inline_schema_defs(item, defs) for item in node]
    if not isinstance(node, dict):
        return node

    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        resolved = _inline_schema_defs(defs.get(ref.rsplit("/", 1)[-1], {}), defs)
        extra = {
            key: _inline_schema_defs(value, defs)
            for key, value in node.items()
            if key != "$ref"
        }
        if extra and isinstance(resolved, dict):
            return {**resolved, **extra}
        return resolved
    return {key: _inline_schema_defs(value, defs) for key, value in node.items()}


def _openapi_body_schema(model: Any) -> dict[str, Any]:
    """Inline nested `$defs` so requestBody refs resolve in the OpenAPI document."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    return _inline_schema_defs(schema, defs)


class ApiRoute(APIRoute):
    """Route that runs declared auth before FastAPI reads the body."""

    error_style: ErrorStyle = DEFAULT_ERROR_STYLE
    auth_dependency: Callable[..., Any] | None = None

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        super().__init__(path, endpoint, **kwargs)
        model = _json_body_model(endpoint)
        if model is None:
            return
        extra = dict(self.openapi_extra or {})
        extra.setdefault(
            "requestBody",
            {
                "required": True,
                "content": {
                    "application/json": {"schema": _openapi_body_schema(model)}
                },
            },
        )
        self.openapi_extra = extra

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()
        # Read from the class: a function stored on the instance is a descriptor
        # and would bind `self` as the first argument.
        auth_dependency = type(self).auth_dependency
        error_style = type(self).error_style
        reads_json = self.body_field is not None and not isinstance(
            self.body_field.field_info, params.Form
        )
        endpoint_module = getattr(self.endpoint, "__module__", "route")

        async def route_handler(request: Request) -> Response:
            request.scope["handler"] = endpoint_module
            if auth_dependency is not None:
                await auth_dependency(request)
            if reads_json:
                await _load_json_body(request, error_style)
            return await original(request)

        return route_handler


def domain_router(
    *,
    errors: ErrorStyle | None = None,
    auth: Callable[..., Any] | None = None,
    **kwargs: Any,
) -> APIRouter:
    """APIRouter whose routes share one error shape and optional auth gate."""
    if "route_class" in kwargs:
        raise TypeError("domain_router does not accept route_class")
    style = errors or DEFAULT_ERROR_STYLE

    class _Route(ApiRoute):
        error_style = style
        auth_dependency = auth

    kwargs["route_class"] = _Route
    dependencies = list(kwargs.pop("dependencies", None) or [])
    if auth is not None:
        dependencies.append(Depends(auth))
    return APIRouter(dependencies=dependencies or None, **kwargs)
