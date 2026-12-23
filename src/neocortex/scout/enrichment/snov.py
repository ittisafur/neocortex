"""Snov.io domain emails finder (OAuth client-credentials).

Ported from `scout-legacy/apps/api/src/providers/enrichment/snov-provider.ts`.

Outbound HTTP via `workers.fetch`. Client-side AbortSignal timeout from the
TS port is skipped (Workers platform timeout applies).
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote, urlencode

from workers import fetch

from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    error_detail,
    is_rotate_status,
    normalize_email,
)


# Domain search is asynchronous: start a task, then poll for its result.
_DOMAIN_EMAILS = "https://api.snov.io/v2/domain-search/domain-emails"
_POLL_ATTEMPTS = 5
_POLL_SECONDS = 2


class SnovProvider:
    name = "snov"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        client_id = getattr(self._env, "SNOV_CLIENT_ID", "") or ""
        client_secret = getattr(self._env, "SNOV_CLIENT_SECRET", "") or ""
        return bool(str(client_id).strip() and str(client_secret).strip())

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        domain = (input.get("domain") or "").strip()
        if not domain:
            return []
        token = await self._get_access_token()

        started = await self._call(
            f"{_DOMAIN_EMAILS}/start?{urlencode({'domain': domain})}", "POST", token
        )
        task_hash = (started.get("meta") or {}).get("task_hash") or ""
        if not task_hash:
            raise RuntimeError("Snov search failed: no task_hash")

        for _ in range(_POLL_ATTEMPTS):
            await asyncio.sleep(_POLL_SECONDS)
            result = await self._call(
                f"{_DOMAIN_EMAILS}/result/{quote(task_hash, safe='')}", "GET", token
            )
            if result.get("status") == "completed":
                return [
                    enrich_person(
                        source_provider=self.name,
                        email=normalize_email(row.get("email") or ""),
                        confidence=0.55,
                    )
                    for row in (result.get("data") or [])[:5]
                    if isinstance(row, dict)
                ]
        raise RuntimeError("Snov search failed: result not ready in time")

    async def _call(self, url: str, method: str, token: str) -> dict[str, Any]:
        res = await fetch(
            url, method=method, headers={"Authorization": f"Bearer {token}"}
        )
        if not (200 <= res.status < 300):
            message = f"Snov search HTTP {res.status}{await error_detail(res, token)}"
            if is_rotate_status(res.status):
                raise ProviderRotateError(message, res.status)
            raise RuntimeError(message)
        return await res.json()

    async def _get_access_token(self) -> str:
        client_id = (getattr(self._env, "SNOV_CLIENT_ID", "") or "").strip()
        client_secret = (getattr(self._env, "SNOV_CLIENT_SECRET", "") or "").strip()
        body = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            }
        )

        res = await fetch(
            "https://api.snov.io/v1/oauth/access_token",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=body,
        )

        if not (200 <= res.status < 300):
            raise ProviderRotateError(f"Snov auth HTTP {res.status}", res.status)

        data = await res.json()
        token = data.get("access_token") or ""
        if not token:
            raise ProviderRotateError("Snov auth missing token", 401)
        return token
