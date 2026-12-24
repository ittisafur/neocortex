"""Drive the FastAPI app in-process from the fake request objects tests already use."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlencode, urlparse

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def _ensure_workers() -> None:
    if "workers" not in sys.modules:
        try:
            import workers  # noqa: F401
        except ModuleNotFoundError:
            fake_workers = types.ModuleType("workers")

            class _FakeResponse:
                def __init__(
                    self,
                    body: str = "",
                    status: int = 200,
                    headers: dict | None = None,
                ) -> None:
                    self.body = body
                    self.status = status
                    self.headers = headers or {}

            fake_workers.Response = _FakeResponse
            sys.modules["workers"] = fake_workers

    workers_mod = sys.modules["workers"]
    if not hasattr(workers_mod, "Response"):

        class _FakeResponse:
            def __init__(
                self, body: str = "", status: int = 200, headers: dict | None = None
            ) -> None:
                self.body = body
                self.status = status
                self.headers = headers or {}

        workers_mod.Response = _FakeResponse
    if not hasattr(workers_mod, "Blob"):

        class _FakeBlob:
            def __init__(
                self, blob_parts, content_type: str | None = None, **_kwargs
            ) -> None:
                self.blob_parts = blob_parts
                self.content_type = content_type

        workers_mod.Blob = _FakeBlob
    if not hasattr(workers_mod, "fetch"):

        async def _fake_fetch(url: str, **kwargs: Any):
            return workers_mod.Response(body="", status=200, headers={})

        workers_mod.fetch = _fake_fetch


_ensure_workers()

from neocortex.api.app import app  # noqa: E402


class CallHeaders:
    """Case-insensitive header map; last value wins, matching typical `.get`."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = pairs
        self._map = {key.lower(): value for key, value in pairs}

    def get(self, key: str, default: Any = None) -> Any:
        return self._map.get(key.lower(), default)

    def __getitem__(self, key: str) -> str:
        return self._map[key.lower()]

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key.lower() in self._map

    def items(self):
        return self._map.items()


class CallResult:
    def __init__(
        self,
        status: int,
        body: str,
        headers: CallHeaders,
        header_list: list[tuple[str, str]],
        raw_body: bytes,
    ) -> None:
        self.status = status
        self.body = body
        self.headers = headers
        self.header_list = header_list
        self.raw_body = raw_body


_GET_HEADER_NAMES = (
    "authorization",
    "content-type",
    "cookie",
    "signature",
    "user-agent",
    "cf-connecting-ip",
)


def _header_pairs(headers: Any) -> list[tuple[bytes, bytes]]:
    if not headers:
        return []
    if hasattr(headers, "items"):
        items = headers.items()
    elif hasattr(headers, "get"):
        items = []
        for name in _GET_HEADER_NAMES:
            value = headers.get(name)
            if value is None:
                value = headers.get(name.title())
            if value is not None:
                items.append((name, value))
    else:
        raise TypeError("request headers must provide items() or get()")
    pairs: list[tuple[bytes, bytes]] = []
    for key, value in items:
        if value is None:
            continue
        pairs.append((str(key).lower().encode("latin-1"), str(value).encode("latin-1")))
    return pairs


def _query_from_request(request: Any) -> str:
    raw_url = getattr(request, "url", None)
    if not raw_url:
        return ""
    raw = raw_url if isinstance(raw_url, str) else str(raw_url)
    if "://" not in raw:
        raw = f"http://test{raw if raw.startswith('/') else '/' + raw}"
    return urlparse(raw).query


def _encode_body(body: Any) -> bytes:
    if body is None:
        return b""
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    if isinstance(body, str):
        return body.encode("utf-8")
    return json.dumps(body).encode("utf-8")


async def _body_bytes(request: Any, method: str) -> tuple[bytes, str | None]:
    form = getattr(request, "_form", None)
    if form:
        return urlencode(form).encode("utf-8"), "application/x-www-form-urlencoded"

    if hasattr(request, "_body"):
        return _encode_body(request._body), None

    if method in ("GET", "HEAD"):
        return b"", None

    text = getattr(request, "text", None)
    if callable(text):
        raw = await text()
        if raw is None:
            return b"", None
        return (raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)), None

    json_method = getattr(request, "json", None)
    if callable(json_method):
        data = await json_method()
        if data is None:
            return b"", None
        return _encode_body(data), None
    return b"", None


async def call(request: Any, env: Any, path: str, method: str) -> CallResult:
    """Send `request` through the FastAPI app and return status/body/headers.

    A legacy `handle()` returning None is the 404 `{"error": "not found", "path": ...}`
    body from the app.
    """
    method = (method or "GET").upper()
    query = _query_from_request(request)
    body, form_content_type = await _body_bytes(request, method)
    headers = _header_pairs(getattr(request, "headers", None))
    if form_content_type and not any(k == b"content-type" for k, _ in headers):
        headers.append((b"content-type", form_content_type.encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(path),
        "raw_path": path.encode("utf-8"),
        "query_string": query.encode("utf-8"),
        "headers": headers,
        "client": ("testclient", 50000),
        "server": ("test", 80),
        "env": env,
    }

    messages: list[dict[str, Any]] = []
    sent_body = False

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    await app(scope, receive, send)

    status = 500
    raw_headers: list[tuple[bytes, bytes]] = []
    chunks: list[bytes] = []
    for message in messages:
        if message["type"] == "http.response.start":
            status = int(message["status"])
            raw_headers = list(message.get("headers") or [])
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body") or b"")

    header_list = [
        (k.decode("latin-1"), v.decode("latin-1")) for k, v in raw_headers
    ]
    raw_body = b"".join(chunks)
    return CallResult(
        status=status,
        body=raw_body.decode("utf-8", "replace"),
        headers=CallHeaders(header_list),
        header_list=header_list,
        raw_body=raw_body,
    )
