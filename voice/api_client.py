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


def _sync_request(method: str, path: str, payload: Optional[dict[str, Any]], timeout: float) -> Any:
    with httpx.Client(timeout=timeout) as client:
        res = client.request(method, f"{_base()}{path}", headers=_headers(), json=payload)
        res.raise_for_status()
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
