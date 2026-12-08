from __future__ import annotations

import asyncio
import os
from typing import Any, Optional

import httpx

_MEM: dict[str, list[dict[str, Any]]] = {
    "appointments": [],
    "call_logs": [],
    "error_logs": [],
    "metrics": [],
}


def worker_configured() -> bool:
    return bool(os.getenv("WORKER_URL") and os.getenv("AGENT_API_TOKEN"))


def _base() -> str:
    return os.getenv("WORKER_URL", "").rstrip("/")


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {os.getenv('AGENT_API_TOKEN', '')}",
        "Content-Type": "application/json",
    }


ERROR_BODY_SNIPPET_CHARS = 300
# Worker calls made while the lead waits on a tool (availability, booking).
# The 8 s default left callers in ~38 s of silence on a slow tool chain.
TOOL_TIMEOUT_SECONDS = 4.0


class WorkerRequestError(httpx.HTTPStatusError):
    """Non-2xx Worker reply; str() carries the status and a body snippet."""

    def __init__(self, method: str, path: str, response: httpx.Response) -> None:
        self.status_code = response.status_code
        try:
            body = response.text
        except Exception:
            body = ""
        self.body_snippet = " ".join((body or "").split())[:ERROR_BODY_SNIPPET_CHARS]
        super().__init__(
            f"{method} {path} -> HTTP {self.status_code}: {self.body_snippet or '<empty body>'}",
            request=response.request,
            response=response,
        )


def _sync_request(method: str, path: str, payload: Optional[dict[str, Any]], timeout: float) -> Any:
    with httpx.Client(timeout=timeout) as client:
        res = client.request(method, f"{_base()}{path}", headers=_headers(), json=payload)
        if res.status_code >= 400:
            raise WorkerRequestError(method, path, res)
        return res.json()


async def worker_request(
    method: str,
    path: str,
    payload: Optional[dict[str, Any]] = None,
    timeout: float = 8.0,
) -> Any:
    if not worker_configured():
        raise RuntimeError("WORKER_URL or AGENT_API_TOKEN is not set")
    return await asyncio.to_thread(_sync_request, method, path, payload, timeout)
