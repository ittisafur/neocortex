"""Temporary bridge from FastAPI to unconverted `handle()` modules.

Legacy handlers expect the Workers Request surface (`url`, `method`,
`headers.get`, `json()`, `text()`, form helpers). This adapter is removed
once every domain module is a FastAPI router.
"""

from __future__ import annotations

import json
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

from neocortex.api.deps import get_env
from neocortex.api.errors import not_found_body
from neocortex.api.forms import read_form_pairs
from neocortex.api.registry import iter_route_modules
from neocortex.api.responses import (
    apply_raw_headers,
    header_pairs,
    json_response,
    stream_response,
)

# Today's dispatch order lives in `registry.ROUTE_MODULES`. A module that
# grows a `router` is mounted by the app and dropped from this bridge.


def _legacy_handlers():
    handlers = []
    for module in iter_route_modules():
        if getattr(module, "router", None) is not None:
            continue
        handle = getattr(module, "handle", None)
        if handle is not None:
            handlers.append(handle)
    return tuple(handlers)


class _FormAdapter:
    """Form pairs → the `entries()` / `get()` surface zadarma reads."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = pairs

    def entries(self):
        return iter(self._pairs)

    def get(self, key: str, default: Any = None) -> Any:
        for name, value in self._pairs:
            if name == key:
                return value
        return default

    def items(self):
        return iter(self._pairs)

    def __iter__(self):
        return iter(self._pairs)


class LegacyRequest:
    """Starlette Request presented as the native Workers Request surface."""

    def __init__(self, request: Request) -> None:
        self._request = request
        self.method = request.method
        self.url = str(request.url)
        self.headers = request.headers

    async def json(self) -> Any:
        return json.loads(await self.text())

    async def text(self) -> str:
        body = await self._request.body()
        return body.decode("utf-8", "replace").removeprefix("\ufeff")

    async def body(self) -> bytes:
        return await self._request.body()

    async def bytes(self) -> bytes:
        return await self._request.body()

    async def form_data(self) -> _FormAdapter:
        return _FormAdapter(await read_form_pairs(self._request))

    async def formData(self) -> _FormAdapter:
        return await self.form_data()


def _content_type(pairs: list[tuple[str, str]]) -> str:
    for key, value in pairs:
        if key.lower() == "content-type":
            return value
    return ""


def _buffered(content: str | bytes, status: int, pairs: list[tuple[str, str]]) -> Response:
    return apply_raw_headers(
        Response(content=content, status_code=status),
        pairs,
        skip_content_length=True,
    )


async def _workers_to_starlette(response: Any) -> Response:
    status = int(getattr(response, "status", 200) or 200)
    pairs = header_pairs(getattr(response, "headers", None) or {})
    content_type = _content_type(pairs)
    body = getattr(response, "body", None)

    if body is None:
        return _buffered(b"", status, pairs)
    if isinstance(body, str):
        return _buffered(body, status, pairs)
    if isinstance(body, (bytes, bytearray)):
        return _buffered(bytes(body), status, pairs)

    lowered = content_type.lower()
    if lowered.startswith("application/json") or lowered.startswith("text/"):
        content = await response.bytes()
        return _buffered(content, status, pairs)

    return stream_response(body, headers=pairs, status=status)


async def dispatch_legacy(request: Request) -> Response:
    """Try remaining `handle()` modules; unmatched API paths 404 as today."""
    env = get_env(request)
    path = request.url.path
    method = (request.method or "GET").upper()
    legacy_request = LegacyRequest(request)
    request.scope["handler"] = "dispatch"

    for module_handle in _legacy_handlers():
        result = await module_handle(legacy_request, env, path, method)
        if result is not None:
            request.scope["handler"] = getattr(module_handle, "__module__", "route")
            return await _workers_to_starlette(result)

    request.scope["handler"] = "api_404"
    headers: dict[str, str] = {}
    if path.startswith("/webhooks/"):
        headers["x-neocortex-unmatched"] = "1"
        request.scope["skip_request_log"] = True
    return json_response(not_found_body(path), status=404, headers=headers)
