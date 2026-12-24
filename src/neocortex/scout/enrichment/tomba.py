"""Tomba email-finder (for a person we can already name) + domain-search.

API: https://docs.tomba.io/api/finder, credits:
https://docs.tomba.io/usage-and-quotas
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.hunter import known_person, percent, text, with_email
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    error_detail,
    normalize_email,
)
from neocortex.scout.enrichment.schemas import TOMBA_ENVELOPE, TOMBA_ROW, tomba_data
from neocortex.scout.free_tier import secret, spend

_API = "https://api.tomba.io/v1"
# The most the free plan allows, and all of it costs one credit.
_SEARCH_LIMIT = 10
# Every returned email is verified later, from other small allowances.
_MAX_PEOPLE = 5


class TombaProvider:
    name = "tomba"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return bool(
            secret(self._env, "TOMBA_API_KEY") and secret(self._env, "TOMBA_API_SECRET")
        )

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        domain = text(input.get("domain"))
        if not domain or not self.is_configured():
            return []

        person = known_person(input)
        if person:
            found = await self._find_email(domain, person)
            if found:
                return [found]

        data = await self._get(
            "domain-search",
            {"domain": domain, "limit": str(_SEARCH_LIMIT), "type": "personal"},
        )
        emails = data.emails
        people = [
            self._map_row(row)
            for row in (emails if isinstance(emails, list) else [])
            if isinstance(row, dict)
        ]
        titles = [str(t).strip().lower() for t in (input.get("titles") or []) if t]

        def rank(p: dict[str, Any]) -> tuple[bool, float]:
            title = p["title"].lower()
            return any(t and t in title for t in titles), p["confidence"]

        people = [p for p in people if p["email"]]
        return sorted(people, key=rank, reverse=True)[:_MAX_PEOPLE]

    def _map_row(self, row: dict[str, Any]) -> dict[str, Any]:
        parsed = TOMBA_ROW.validate_python(row)
        first, last = text(parsed.first_name), text(parsed.last_name)
        # `phone_number` is only a yes/no flag here, so it is not mapped.
        return enrich_person(
            source_provider=self.name,
            first_name=first,
            last_name=last,
            full_name=text(parsed.full_name)
            or " ".join(p for p in (first, last) if p),
            title=text(parsed.position),
            email=normalize_email(text(parsed.email)),
            linkedin_url=text(parsed.linkedin),
            confidence=percent(parsed.score),
        )

    async def _find_email(
        self, domain: str, person: dict[str, Any]
    ) -> dict[str, Any] | None:
        data = await self._get(
            "email-finder",
            {
                "domain": domain,
                "first_name": text(person.get("first_name")),
                "last_name": text(person.get("last_name")),
            },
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
            linkedin_url=text(data.linkedin),
        )

    async def _get(self, path: str, params: dict[str, str]):
        """The `data` object of a response; costs one credit at most."""
        key = secret(self._env, "TOMBA_API_KEY")
        api_secret = secret(self._env, "TOMBA_API_SECRET")
        await spend(self._env, "tomba", 1)
        res = await fetch(
            f"{_API}/{path}?{urlencode(params)}",
            method="GET",
            headers={"X-Tomba-Key": key, "X-Tomba-Secret": api_secret},
        )
        # 451: this person asked Tomba not to share their data.
        if res.status == 451:
            return tomba_data({})
        if not (200 <= res.status < 300):
            detail = await error_detail(res, key, api_secret)
            # Tomba answers 400 for some bad keys; report those as 401 so the
            # router pauses the provider like for any other refused key.
            bad_key = "authentication_failed" in detail or "api_key_expired" in detail
            raise ProviderRotateError(
                f"Tomba HTTP {res.status}{detail}", 401 if bad_key else res.status
            )
        body = await res.json()
        parsed = TOMBA_ENVELOPE.validate_python(body) if isinstance(body, dict) else TOMBA_ENVELOPE.validate_python({})
        return tomba_data(parsed.data)
