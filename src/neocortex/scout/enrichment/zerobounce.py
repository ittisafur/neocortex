"""ZeroBounce email verification.

API: https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails

Outbound HTTP via `workers.fetch`. Status strings returned lowercase.
Client-side AbortSignal timeout from the TS port is skipped.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.enrichment.schemas import ZEROBOUNCE
from neocortex.scout.free_tier import secret, spend


class ZeroBounceProvider:
    name = "zerobounce"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return bool(secret(self._env, "ZEROBOUNCE_API_KEY"))

    async def verify_email(self, email: str) -> str:
        api_key = secret(self._env, "ZEROBOUNCE_API_KEY")
        await spend(self._env, "zerobounce", 1)
        # POST, so that the key stays out of the URL (there is no key header).
        res = await fetch(
            "https://api.zerobounce.net/v2/validate",
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=urlencode({"api_key": api_key, "email": email}),
        )
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"ZeroBounce HTTP {res.status}{await error_detail(res, api_key)}",
                res.status,
            )

        data = await res.json()
        if not isinstance(data, dict):
            return "unknown_provider"
        parsed = ZEROBOUNCE.validate_python(data)
        # A bad key and an empty balance share one documented body,
        # {"error": "Invalid API Key or your account ran out of credits"}.
        if parsed.error:
            raise ProviderRotateError("ZeroBounce: invalid API key or no credits", 402)
        status = str(parsed.status or "").lower()
        if status == "valid":
            return "valid"
        if status in ("catch-all", "catch_all"):
            return "catch_all"
        if status == "do_not_mail":
            sub = str(parsed.sub_status or "").lower()
            # Role mailboxes are reachable; catch-all ones cannot be probed.
            if sub == "role_based":
                return "unknown"
            if sub == "role_based_catch_all":
                return "catch_all"
            return "invalid"
        if status in ("invalid", "spamtrap", "abuse"):
            return "invalid"
        if status == "unknown":
            return "unknown"
        return "unknown_provider"
