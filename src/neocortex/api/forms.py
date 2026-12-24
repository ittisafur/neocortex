"""Shared form body loader for Workers and Starlette requests.

Never call `request.form()`: it needs a multipart parser and still returns
the last duplicate. These pairs keep the first match, as JS FormData does.
"""

from __future__ import annotations

import email
import email.policy
from typing import Any
from urllib.parse import parse_qsl


async def read_form_pairs(request: Any) -> list[tuple[str, str]]:
    """Parse urlencoded or multipart form bytes into `(name, value)` pairs."""
    raw = await request.body()
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    elif not isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw or b"")
    else:
        raw = bytes(raw)

    headers = getattr(request, "headers", None)
    content_type = ""
    if headers is not None and hasattr(headers, "get"):
        content_type = headers.get("content-type") or headers.get("Content-Type") or ""

    if content_type.lower().startswith("multipart/form-data"):
        msg = email.message_from_bytes(
            b"content-type: " + content_type.encode("latin-1") + b"\r\n\r\n" + raw,
            policy=email.policy.HTTP,
        )
        pairs: list[tuple[str, str]] = []
        for part in msg.iter_parts():
            if part.get_filename() is not None:
                continue
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            payload = part.get_payload(decode=True) or b""
            if isinstance(payload, str):
                value = payload
            else:
                value = payload.decode("utf-8", "replace")
            pairs.append((str(name), value))
        return pairs

    return parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)
