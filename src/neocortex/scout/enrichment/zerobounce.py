"""ZeroBounce email verification.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/zerobounce-provider.ts`.

Outbound HTTP via `workers.fetch`. Status strings returned lowercase.
Client-side AbortSignal timeout from the TS port is skipped.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, is_rotate_status


class ZeroBounceProvider:
    name = "zerobounce"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        key = getattr(self._env, "ZEROBOUNCE_API_KEY", "") or ""
        return bool(str(key).strip())

    async def verify_email(self, email: str) -> str:
        api_key = (getattr(self._env, "ZEROBOUNCE_API_KEY", "") or "").strip()
        params = urlencode({"api_key": api_key, "email": email})
        url = f"https://api.zerobounce.net/v2/validate?{params}"

        res = await fetch(url, method="GET")
        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(f"ZeroBounce HTTP {res.status}", res.status)
            return "unknown_provider"

        data = await res.json()
        status = (data.get("status") or "").lower()
        if status == "valid":
            return "valid"
        if status in ("catch-all", "catch_all"):
            return "catch_all"
        if status in ("invalid", "spamtrap", "abuse", "do_not_mail"):
            return "invalid"
        if status == "unknown":
            return "unknown"
        return "unknown_provider"
