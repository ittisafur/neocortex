"""My-Addr email verification.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/myaddr-provider.ts`.

Outbound HTTP via `workers.fetch`. Status strings returned lowercase
(`valid` / `invalid` / `catch_all` / …). Client-side AbortSignal timeout
from the TS port is skipped.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, is_rotate_status


def map_myaddr_response(raw: str) -> str:
    """Parse My-Addr pipe response → lowercase email status.

    Formats: status | status|substatus | status|sub|mx|site|lang
    """
    parts = [p.strip().lower() for p in raw.strip().split("|")]
    status = parts[0] if parts else ""
    substatus = parts[1] if len(parts) > 1 else ""

    if status in ("disallowed", "need_email"):
        raise ProviderRotateError(f"My-Addr {status}")

    if status == "ok":
        return "valid"

    if status == "fail":
        if "catch_all" in substatus or substatus == "catch-all":
            return "catch_all"
        return "invalid"

    if status == "unknown":
        if "catch_all" in substatus or substatus == "catch-all":
            return "catch_all"
        return "unknown"

    if "catch_all" in substatus:
        return "catch_all"
    return "unknown_provider"


class MyAddrProvider:
    name = "myaddr"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        secret = getattr(self._env, "MY_ADDR_API_SECRET", "") or ""
        return bool(str(secret).strip())

    async def verify_email(self, email: str) -> str:
        secret = (getattr(self._env, "MY_ADDR_API_SECRET", "") or "").strip()
        params = urlencode({"secret": secret, "email": email, "ext": "1"})
        url = f"https://api.my-addr.com/email/api.php?{params}"

        try:
            res = await fetch(url, method="GET")
            if not (200 <= res.status < 300):
                if is_rotate_status(res.status):
                    raise ProviderRotateError(f"My-Addr HTTP {res.status}", res.status)
                return "unknown_provider"

            text = await res.text()
            return map_myaddr_response(text)
        except ProviderRotateError:
            raise
        except Exception as exc:  # noqa: BLE001 - rotate on transport failure
            raise ProviderRotateError(f"My-Addr request failed: {exc}") from exc
