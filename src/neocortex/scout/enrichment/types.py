"""Shared types + helpers for Scout enrichment providers.

Ported from `scout-legacy/apps/api/src/providers/enrichment/types.ts`.

Deviations from the TS source:
  - Email statuses are lowercase strings (`valid`, not `VALID`).
  - `normalize_email` returns `""` (not `None`/`null`) when invalid.
  - Person dicts are snake_case and never bind `None` (use `""` / `0`).
  - `ENRICH_FETCH_MS` / AbortSignal timeouts are documented but not
    enforced — same gap as `website_fetcher` (Workers platform timeout).
"""

from __future__ import annotations

import re
from typing import Any, NotRequired, TypedDict

# Bound outbound enrichment API calls in the TS port (AbortSignal.timeout).
# NOT enforced here — see module docstring.
ENRICH_FETCH_MS = 20_000

EMAIL_STATUSES = frozenset(
    {"unknown", "valid", "invalid", "catch_all", "unknown_provider"}
)


class FindPeopleInput(TypedDict):
    domain: str
    company_name: str
    titles: list[str]
    location: NotRequired[str]
    evidence: NotRequired[list[str]]
    # {kind: "email"|"phone", value, source_path} from website_signals.
    contact_hits: NotRequired[list[dict]]
    business_phone: NotRequired[str]
    # People already found in this run by name only, for an email lookup.
    known_people: NotRequired[list[dict]]
    # Rejected lead: read its own website but spend no provider credits.
    website_only: NotRequired[bool]


class ProviderRotateError(Exception):
    """Signal that the enrichment router should try the next provider."""

    def __init__(
        self,
        message: str,
        status: int | None = None,
        *,
        retriable: bool = True,
        retry_after_sec: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retriable = retriable
        self.retry_after_sec = retry_after_sec


def is_rotate_status(status: int) -> bool:
    return status in (401, 402, 403, 429) or status >= 500


def is_abort_error(error: object) -> bool:
    if error is None or not isinstance(error, object):
        return False
    name = getattr(error, "name", "") or type(error).__name__
    message = str(error)
    return (
        name in ("AbortError", "TimeoutError")
        or bool(re.search(r"aborted|timeout", message, re.I))
    )


async def error_detail(response: Any, *secrets: str) -> str:
    """Short provider error body for the usage log, without credentials or
    addresses. A bare status code hides why a provider refuses us."""
    try:
        text = " ".join(str(await response.text()).split())
    except Exception:  # noqa: BLE001 - diagnostics only
        return ""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = re.sub(r"[\w.+-]+@[\w.-]+", "<email>", text)
    return f": {text[:300]}" if text else ""


def normalize_email(email: str | None) -> str:
    """Lowercase + trim an email; return `""` when missing/invalid."""
    if not email:
        return ""
    trimmed = email.strip().lower()
    if "@" not in trimmed:
        return ""
    return trimmed


def enrich_person(
    *,
    source_provider: str,
    full_name: str = "",
    first_name: str = "",
    last_name: str = "",
    title: str = "",
    email: str = "",
    email_status: str = "unknown",
    phone: str = "",
    linkedin_url: str = "",
    confidence: float = 0.0,
) -> dict[str, Any]:
    """Build a never-null person dict (snake_case)."""
    status = email_status if email_status in EMAIL_STATUSES else "unknown"
    return {
        "full_name": full_name or "",
        "first_name": first_name or "",
        "last_name": last_name or "",
        "title": title or "",
        "email": normalize_email(email) if email else "",
        "email_status": status,
        "phone": phone or "",
        "linkedin_url": linkedin_url or "",
        "source_provider": source_provider or "",
        "confidence": float(confidence) if confidence is not None else 0.0,
    }


def dedupe_people(people: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dedupe by email (prefer higher confidence); keep unique no-email rows.
    A no-email row for someone who also has an email row fills its blanks."""
    by_email: dict[str, dict[str, Any]] = {}
    no_email: list[dict[str, Any]] = []

    for person in people:
        email = normalize_email(person.get("email") or "")
        if not email:
            key = f"{(person.get('full_name') or '').lower()}|{(person.get('title') or '').lower()}"
            if not any(
                f"{(p.get('full_name') or '').lower()}|{(p.get('title') or '').lower()}" == key
                for p in no_email
            ):
                no_email.append(person)
            continue
        existing = by_email.get(email)
        conf = float(person.get("confidence") or 0)
        if existing is None or conf > float(existing.get("confidence") or 0):
            merged = dict(person)
            merged["email"] = email
            by_email[email] = merged

    by_name = {
        name: person
        for person in by_email.values()
        if (name := (person.get("full_name") or "").strip().lower())
    }
    unmatched: list[dict[str, Any]] = []
    for person in no_email:
        match = by_name.get((person.get("full_name") or "").strip().lower())
        if match is None:
            unmatched.append(person)
            continue
        for key in ("first_name", "last_name", "title", "phone", "linkedin_url"):
            match[key] = match.get(key) or person.get(key) or ""

    return [*by_email.values(), *unmatched]
