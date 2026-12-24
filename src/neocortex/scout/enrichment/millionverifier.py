"""MillionVerifier email verification.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/millionverifier-provider.ts`.

Outbound HTTP via `workers.fetch`. Status strings returned lowercase.
Client-side AbortSignal timeout from the TS port is skipped.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.schemas import MILLIONVERIFIER
from neocortex.scout.enrichment.types import ProviderRotateError, is_rotate_status


class MillionVerifierProvider:
    name = "millionverifier"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        key = getattr(self._env, "MILLIONVERIFIER_API_KEY", "") or ""
        return bool(str(key).strip())

    async def verify_email(self, email: str) -> str:
        api_key = (getattr(self._env, "MILLIONVERIFIER_API_KEY", "") or "").strip()
        params = urlencode({"api": api_key, "email": email, "timeout": "10"})
        url = f"https://api.millionverifier.com/api/v3/?{params}"

        res = await fetch(url, method="GET")
        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(
                    f"MillionVerifier HTTP {res.status}", res.status
                )
            return "unknown_provider"

        data = await res.json()
        parsed = MILLIONVERIFIER.validate_python(data) if isinstance(data, dict) else None
        # A 200 with an error body is a bad key or an empty balance.
        if parsed is not None and str(parsed.error or "").strip():
            raise ProviderRotateError(
                "MillionVerifier: invalid API key or no credits", 402
            )
        result = (parsed.result or "").lower() if parsed is not None else ""
        if result in ("ok", "valid"):
            return "valid"
        if result in ("catch_all", "catch-all"):
            return "catch_all"
        if result in ("invalid", "disposable", "unknown"):
            return "unknown" if result == "unknown" else "invalid"
        return "unknown"
