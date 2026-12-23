"""Apollo.io mixed people search + match enrich.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/apollo-provider.ts`.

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
    error_detail,
    is_rotate_status,
    normalize_email,
)


def build_apollo_search_url(domain: str, titles: list[str]) -> str:
    """Apollo reads search filters from the query string. The domain filter is
    `q_organization_domains_list[]`; an unknown name would be ignored and
    return people from unrelated companies."""
    params = [("q_organization_domains_list[]", domain)]
    params += [("person_titles[]", str(t)) for t in titles[:10]]
    params.append(("per_page", "5"))
    return f"https://api.apollo.io/api/v1/mixed_people/api_search?{urlencode(params)}"


class ApolloProvider:
    name = "apollo"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        key = getattr(self._env, "APOLLO_API_KEY", "") or ""
        return bool(str(key).strip())

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        api_key = (getattr(self._env, "APOLLO_API_KEY", "") or "").strip()
        domain = (input.get("domain") or "").strip()
        if not api_key or not domain:
            return []

        res = await fetch(
            build_apollo_search_url(domain, list(input.get("titles") or [])),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Cache-Control": "no-cache",
                "X-Api-Key": api_key,
            },
        )

        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(
                    f"Apollo search HTTP {res.status}{await error_detail(res, api_key)}",
                    res.status,
                )
            raise RuntimeError(f"Apollo search failed: {res.status}")

        data = await res.json()
        people = data.get("people") or []
        results: list[dict[str, Any]] = []

        for person in people[:5]:
            email = normalize_email(person.get("email") or "")
            if not email and (
                person.get("id")
                or person.get("name")
                or (person.get("first_name") and person.get("last_name"))
            ):
                email = await self._match_email(api_key, person, domain) or ""

            first = person.get("first_name") or ""
            last = person.get("last_name") or ""
            full = person.get("name") or " ".join(p for p in (first, last) if p)
            results.append(
                enrich_person(
                    source_provider=self.name,
                    first_name=first,
                    last_name=last,
                    full_name=full,
                    title=person.get("title") or "",
                    email=email,
                    linkedin_url=person.get("linkedin_url") or "",
                    confidence=0.75 if email else 0.45,
                )
            )

        return results

    async def _match_email(
        self, api_key: str, person: dict[str, Any], domain: str
    ) -> str:
        res = await fetch(
            "https://api.apollo.io/api/v1/people/match",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Cache-Control": "no-cache",
                "X-Api-Key": api_key,
            },
            body=json.dumps(
                {
                    "id": person.get("id"),
                    "first_name": person.get("first_name"),
                    "last_name": person.get("last_name"),
                    "name": person.get("name"),
                    "domain": domain,
                    "reveal_personal_emails": False,
                }
            ),
        )

        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(f"Apollo match HTTP {res.status}", res.status)
            return ""

        data = await res.json()
        return normalize_email(((data.get("person") or {}).get("email")) or "")
