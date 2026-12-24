"""Treg: one prepaid key in front of many contact-data providers.

Docs: https://treg.to/calling.md (HTTP, prices), https://treg.to/routing.md
(routed tools), https://treg.to/catalog/endpoints/<tool id> (inputs, prices).

- `treg.people.email.find`, "flash" route: asks several email finders in
  turn, cheapest first; only a found email is billed.
- `crawl4ai.people.search`: people at a company by job title, billed per
  person returned; an empty answer is free.
"""

from __future__ import annotations

import json
from typing import Any

from workers import fetch

from neocortex.scout.enrichment.hunter import known_person, percent, text, with_email
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    error_detail,
    normalize_email,
)
from neocortex.scout.enrichment.schemas import TREG_EMAIL, TREG_PERSON, TREG_VERIFY, parse_treg
from neocortex.scout.free_tier import secret, spend

_CALL = "https://treg.to/call"
# US dollars. Sent as Treg's own per-call ceiling (it refuses a dearer call
# without charging) and booked in full before each call.
_MAX_COST_USD = 0.005
# A verify is $0.00075; book a little more so a price bump still fits.
_VERIFY_MAX_COST_USD = 0.002
# At $0.00095 per person this stays under the ceiling.
_SEARCH_LIMIT = 5


def _email_at(value: Any, domain: str) -> str:
    """The address if it belongs to the company, else `""`: these providers
    also return private mailboxes and addresses at a former employer."""
    email = normalize_email(text(value))
    host = email.rpartition("@")[2]
    company = domain.lower().removeprefix("www.")
    return email if host == company or host.endswith(f".{company}") else ""


class TregProvider:
    name = "treg"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return bool(secret(self._env, "TREG_API_KEY"))

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        domain = text(input.get("domain"))
        if not domain or not self.is_configured():
            return []

        person = known_person(input)
        if person:
            found = await self._find_email(domain, person)
            if found:
                return [found]
        return await self._search(domain, input.get("titles") or [])

    async def _find_email(
        self, domain: str, person: dict[str, Any]
    ) -> dict[str, Any] | None:
        body = await self._call(
            "treg.people.email.find",
            {
                "domain": domain,
                "first_name": text(person.get("first_name")),
                "last_name": text(person.get("last_name")),
            },
            {"X-Treg-Route": "flash"},
        )
        output = body.output
        if not isinstance(output, dict):
            return None
        parsed = TREG_EMAIL.validate_python(output)
        email = _email_at(parsed.email, domain)
        if not email:
            return None
        confidence = parsed.confidence  # 0-1
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
            confidence = confidence * 100
        return with_email(person, self.name, email, percent(confidence))

    async def _search(self, domain: str, titles: list[Any]) -> list[dict[str, Any]]:
        where: dict[str, Any] = {"company": {"domain": domain}}
        # The filter takes one title.
        title = next((str(t).strip() for t in titles if t and str(t).strip()), "")
        if title:
            where["person"] = {"title": title}
        body = await self._call(
            "crawl4ai.people.search", {"where": where, "limit": _SEARCH_LIMIT}
        )
        rows = body.data
        people = [
            self._map_row(row, domain)
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict)
        ]
        return [p for p in people if p["full_name"] or p["email"]]

    def _map_row(self, row: dict[str, Any], domain: str) -> dict[str, Any]:
        parsed = TREG_PERSON.validate_python(row)
        full_name = text(parsed.name)
        first, _, last = full_name.partition(" ")
        email = parsed.email
        linkedin = text(parsed.linkedin)
        return enrich_person(
            source_provider=self.name,
            full_name=full_name,
            first_name=first,
            last_name=last.strip(),
            title=text(parsed.title),
            email=_email_at(
                email.get("value") if isinstance(email, dict) else "", domain
            ),
            linkedin_url=linkedin if "linkedin.com/" in linkedin else "",
            confidence=0.5,
        )

    async def _call(
        self,
        tool: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
        *,
        max_cost: float = _MAX_COST_USD,
    ):
        token = secret(self._env, "TREG_API_KEY")
        await spend(self._env, "treg", max_cost)
        res = await fetch(
            f"{_CALL}/{tool}",
            method="POST",
            headers={
                "X-Treg-Token": token,
                "Content-Type": "application/json",
                "X-Treg-Route-Max-Cost": str(max_cost),
                **(headers or {}),
            },
            body=json.dumps(payload),
        )
        # 451: this person opted out of people lookups.
        if res.status == 451:
            return parse_treg({})
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"Treg HTTP {res.status}{await error_detail(res, token)}", res.status
            )
        return parse_treg(await res.json())


def map_treg_verify(body: Any) -> str:
    """Map Treg's verify payload onto the shared email statuses."""
    parsed_body = body if hasattr(body, "output") else parse_treg(body)
    output = parsed_body.output
    if not isinstance(output, dict):
        return "unknown"
    parsed = TREG_VERIFY.validate_python(output)
    status = str(parsed.status or "").strip().lower().replace("-", "_")
    if status in ("valid", "invalid", "catch_all"):
        return status
    if status in ("unknown", "unknown_provider"):
        return "unknown"
    if parsed.valid is True:
        return "valid"
    if parsed.valid is False:
        return "invalid"
    return "unknown"


class TregVerifier:
    """Email check on the same Treg key, cap and throttle as the finder."""

    name = "treg"

    def __init__(self, env: Any) -> None:
        self._finder = TregProvider(env)

    def is_configured(self) -> bool:
        return self._finder.is_configured()

    async def verify_email(self, email: str) -> str:
        body = await self._finder._call(
            "treg.people.email.verify",
            {"email": email},
            max_cost=_VERIFY_MAX_COST_USD,
        )
        return map_treg_verify(body)
