"""Verifalia email verification (API v2.7).

API: https://verifalia.com/developers/email-verifications/creating-jobs and
https://verifalia.com/developers/email-verifications/retrieving-jobs
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any
from urllib.parse import quote

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.enrichment.schemas import (
    VERIFALIA_ENTRIES,
    VERIFALIA_ENTRY,
    VERIFALIA_OVERVIEW,
    parse_verifalia,
)
from neocortex.scout.free_tier import secret, spend

_JOBS = "https://api.verifalia.com/v2.7/email-validations"
# Verifalia holds the request open this long (ms) for the result, but may
# answer earlier, so a poll also sleeps first.
_WAIT_MS = 4000
_POLL_ATTEMPTS = 2
_POLL_SECONDS = 1

# Disposable addresses, spam traps and parked servers: never write to these,
# whether the account classifies them as risky or undeliverable.
_NEVER_SEND = frozenset(
    {
        "DomainIsWellKnownDea",
        "MailboxIsDea",
        "MailExchangerIsWellKnownDea",
        "MailExchangerIsHoneypot",
        "MailExchangerIsParked",
    }
)


def map_verifalia_entry(status: Any, classification: Any) -> str:
    """Status first: an account can redefine what each classification covers."""
    if status == "ServerIsCatchAll":
        return "catch_all"
    if status == "Success":
        return "valid"
    if str(status) in _NEVER_SEND or classification == "Undeliverable":
        return "invalid"
    # Timeouts, temporary failures and status codes added later.
    return "unknown"


class VerifaliaProvider:
    name = "verifalia"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return bool(
            secret(self._env, "VERIFALIA_USERNAME")
            and secret(self._env, "VERIFALIA_PASSWORD")
        )

    async def verify_email(self, email: str) -> str:
        await spend(self._env, "verifalia", 1)
        # Standard quality is the one that costs a single credit.
        job = await self._request(
            f"{_JOBS}?waitTime={_WAIT_MS}",
            "POST",
            {"entries": [{"inputData": email}], "quality": "Standard"},
        )
        for _ in range(_POLL_ATTEMPTS):
            overview_raw = job.overview
            overview = (
                VERIFALIA_OVERVIEW.validate_python(overview_raw)
                if isinstance(overview_raw, dict)
                else VERIFALIA_OVERVIEW.validate_python({})
            )
            job_id = overview.id
            if overview.status != "InProgress" or not isinstance(job_id, str):
                break
            await asyncio.sleep(_POLL_SECONDS)
            job = await self._request(
                f"{_JOBS}/{quote(job_id, safe='')}?waitTime={_WAIT_MS}", "GET"
            )

        entries_raw = job.entries
        entries = (
            VERIFALIA_ENTRIES.validate_python(entries_raw)
            if isinstance(entries_raw, dict)
            else None
        )
        rows = entries.data if entries is not None else None
        entry = rows[0] if isinstance(rows, list) and rows else None
        if not isinstance(entry, dict):
            return "unknown"
        parsed_entry = VERIFALIA_ENTRY.validate_python(entry)
        return map_verifalia_entry(parsed_entry.status, parsed_entry.classification)

    async def _request(
        self, url: str, method: str, payload: dict[str, Any] | None = None
    ):
        username = secret(self._env, "VERIFALIA_USERNAME")
        password = secret(self._env, "VERIFALIA_PASSWORD")
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        options: dict[str, Any] = {"headers": {"Authorization": f"Basic {token}"}}
        if payload is not None:
            options["headers"]["Content-Type"] = "application/json"
            options["body"] = json.dumps(payload)
        res = await fetch(url, method=method, **options)
        if not (200 <= res.status < 300):
            detail = await error_detail(res, token, password, username)
            raise ProviderRotateError(f"Verifalia HTTP {res.status}{detail}", res.status)
        return parse_verifalia(await res.json())
