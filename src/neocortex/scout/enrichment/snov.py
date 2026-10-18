"""Snov.io domain emails finder (OAuth client-credentials).

Ported from `scout-legacy/apps/api/src/providers/enrichment/snov-provider.ts`.

Outbound HTTP via `workers.fetch`. Client-side AbortSignal timeout from the
TS port is skipped (Workers platform timeout applies).
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    is_rotate_status,
    normalize_email,
)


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

        res = await fetch(
            "https://api.snov.io/v2/domain-emails-with-info",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            body=json.dumps(
                {
                    "domain": domain,
                    "type": "all",
                    "limit": 5,
                    "lastId": 0,
                }
            ),
        )

        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(f"Snov search HTTP {res.status}", res.status)
            raise RuntimeError(f"Snov search failed: {res.status}")

        data = await res.json()
        rows = data.get("emails") or []
        results: list[dict[str, Any]] = []
        for row in rows:
            first = row.get("firstName") or ""
            last = row.get("lastName") or ""
            full = " ".join(p for p in (first, last) if p)
            results.append(
                enrich_person(
                    source_provider=self.name,
                    first_name=first,
                    last_name=last,
                    full_name=full,
                    title=row.get("position") or "",
                    email=normalize_email(row.get("email") or ""),
                    confidence=0.55,
                )
            )
        return results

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
