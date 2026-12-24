"""JSON responses byte-compatible with `json.dumps` (spaces, ASCII escapes)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterable, Mapping
from typing import Any

from starlette.responses import Response, StreamingResponse


class ApiJSONResponse(Response):
    """App-default JSON response.

    Starlette's JSONResponse uses compact separators and `ensure_ascii=False`.
    Today's handlers use `json.dumps(body)`, which smoke.sh greps as `"ok": true`.
    """

    media_type = "application/json"

    def render(self, content: Any) -> bytes:
        return json.dumps(content).encode("utf-8")


def json_response(
    body: Any,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> ApiJSONResponse:
    return ApiJSONResponse(content=body, status_code=status, headers=headers)


def header_pairs(raw_headers: Any) -> list[tuple[str, str]]:
    if not raw_headers:
        return []
    if isinstance(raw_headers, Mapping) or hasattr(raw_headers, "items"):
        items: Iterable[Any] = raw_headers.items()
    else:
        items = raw_headers
    pairs: list[tuple[str, str]] = []
    for item in items:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            pairs.append((str(item[0]), str(item[1])))
    return pairs


def apply_raw_headers(
    response: Response,
    pairs: list[tuple[str, str]],
    *,
    skip_content_length: bool = False,
) -> Response:
    for key, value in pairs:
        if skip_content_length and key.lower() == "content-length":
            continue
        response.raw_headers.append(
            (key.lower().encode("latin-1"), value.encode("latin-1"))
        )
    return response


async def stream_chunks(body: Any) -> AsyncIterator[bytes]:
    """Yield bytes from a Workers ReadableStream or any async iterable."""
    async for chunk in body:
        to_bytes = getattr(chunk, "to_bytes", None)
        if callable(to_bytes):
            yield to_bytes()
        elif isinstance(chunk, (bytes, bytearray)):
            yield bytes(chunk)
        else:
            yield bytes(chunk)


def stream_response(
    body: Any,
    headers: Any = None,
    status: int = 200,
) -> StreamingResponse:
    """Stream a binary body untouched. Never decode it as text."""
    response = StreamingResponse(stream_chunks(body), status_code=status)
    return apply_raw_headers(response, header_pairs(headers))
