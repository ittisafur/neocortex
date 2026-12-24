"""Hunter.io email-finder (for a person we can already name) + domain-search.

API: https://hunter.io/api-documentation/v2

Outbound HTTP via `workers.fetch`. Client-side AbortSignal timeout from the
TS port is skipped (Workers platform timeout applies).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    error_detail,
    normalize_email,
)
from neocortex.scout.enrichment.schemas import HUNTER_ENVELOPE, HUNTER_ROW, hunter_data
from neocortex.scout.free_tier import secret, spend

_SEARCH_LIMIT = 5


def text(value: Any) -> str:
    """A response field as a string; `""` for null or any other type."""
    return value.strip() if isinstance(value, str) else ""


def percent(value: Any, default: float = 0.6) -> float:
    """A 0-100 score as 0-1; `default` when it is missing or not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return min(max(value / 100, 0.0), 1.0)


def known_person(input: dict[str, Any]) -> dict[str, Any] | None:
    """The first already-named person whose email is worth one lookup."""
    if not text(input.get("domain")):
        return None
    for person in input.get("known_people") or []:
        if (
            isinstance(person, dict)
            and text(person.get("first_name"))
            and text(person.get("last_name"))
            and not normalize_email(text(person.get("email")))
        ):
            return person
    return None


def with_email(
    person: dict[str, Any],
    source_provider: str,
    email: str,
    confidence: float,
    title: str = "",
    linkedin_url: str = "",
) -> dict[str, Any]:
    """`person` plus the email found; what we already knew about them wins."""
    first, last = text(person.get("first_name")), text(person.get("last_name"))
    return enrich_person(
        source_provider=source_provider,
        full_name=text(person.get("full_name")) or f"{first} {last}",
        first_name=first,
        last_name=last,
        title=text(person.get("title")) or title,
        email=email,
        linkedin_url=text(person.get("linkedin_url")) or linkedin_url,
        confidence=confidence,
    )


def build_hunter_domain_search_url(api_key: str, input: dict[str, Any]) -> str:
    """Build Hunter domain-search query URL (exported for unit tests).

    The provider passes no key here: it goes in a header, not the URL.
    `titles` is left out on purpose: from 2027-01-12 a search filtered by job
    title costs 1 credit per email instead of 1 per 10.
    """
    params: dict[str, str] = {
        "limit": str(_SEARCH_LIMIT),
        "type": "personal",
        "decision_maker": "true",
    }
    if api_key:
        params["api_key"] = api_key
    domain = input.get("domain") or ""
    company_name = input.get("company_name") or ""
    if domain:
        params["domain"] = domain
    if company_name:
        params["company"] = company_name
    return f"https://api.hunter.io/v2/domain-search?{urlencode(params)}"


def _map_hunter_row(row: dict[str, Any], source_provider: str) -> dict[str, Any]:
    parsed = HUNTER_ROW.validate_python(row)
    first = text(parsed.first_name)
    last = text(parsed.last_name)
    return enrich_person(
        source_provider=source_provider,
        first_name=first,
        last_name=last,
        full_name=" ".join(p for p in (first, last) if p),
        title=text(parsed.position),
        email=normalize_email(text(parsed.value)),
        phone=text(parsed.phone_number),
        linkedin_url=text(parsed.linkedin),
        confidence=percent(parsed.confidence),
    )


class HunterProvider:
    name = "hunter"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return bool(secret(self._env, "HUNTER_API_KEY"))

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.is_configured():
            return []
        # By company name alone, Hunter may answer for a namesake.
        if not text(input.get("domain")):
            return []

        person = known_person(input)
        if person:
            found = await self._find_email(text(input["domain"]), person)
            if found:
                return [found]

        # 1 credit per 10 emails returned.
        await spend(self._env, "hunter", 1)
        data = await self._get(build_hunter_domain_search_url("", input))
        emails = data.emails
        return [
            _map_hunter_row(row, self.name)
            for row in (emails if isinstance(emails, list) else [])
            if isinstance(row, dict)
        ]

    async def _find_email(
        self, domain: str, person: dict[str, Any]
    ) -> dict[str, Any] | None:
        params = {
            "domain": domain,
            "first_name": text(person.get("first_name")),
            "last_name": text(person.get("last_name")),
        }
        await spend(self._env, "hunter", 1)
        data = await self._get(
            f"https://api.hunter.io/v2/email-finder?{urlencode(params)}"
        )
        email = normalize_email(text(data.email))
        if not email:
            return None
        return with_email(
            person,
            self.name,
            email,
            percent(data.score),
            title=text(data.position),
            linkedin_url=text(data.linkedin_url),
        )

    async def _get(self, url: str):
        """The `data` object of a response; empty model when there is none."""
        api_key = secret(self._env, "HUNTER_API_KEY")
        res = await fetch(url, method="GET", headers={"X-API-KEY": api_key})
        # 451: this person asked Hunter not to share their data.
        if res.status == 451:
            return hunter_data({})
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"Hunter HTTP {res.status}{await error_detail(res, api_key)}",
                res.status,
            )
        body = await res.json()
        parsed = HUNTER_ENVELOPE.validate_python(body) if isinstance(body, dict) else HUNTER_ENVELOPE.validate_python({})
        return hunter_data(parsed.data)
