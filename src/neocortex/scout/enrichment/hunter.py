"""Hunter.io domain-search + email-finder.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/hunter-provider.ts`.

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
    is_rotate_status,
    normalize_email,
)


def build_hunter_domain_search_url(api_key: str, input: dict[str, Any]) -> str:
    """Build Hunter domain-search query URL (exported for unit tests)."""
    params: dict[str, str] = {
        "api_key": api_key,
        "limit": "5",
        "type": "personal",
        "decision_maker": "true",
    }
    domain = input.get("domain") or ""
    company_name = input.get("company_name") or ""
    if domain:
        params["domain"] = domain
    if company_name:
        params["company"] = company_name
    titles = [t.strip() for t in (input.get("titles") or []) if t and str(t).strip()]
    if titles:
        params["job_titles"] = ",".join(titles)
    return f"https://api.hunter.io/v2/domain-search?{urlencode(params)}"


def _map_hunter_row(row: dict[str, Any], source_provider: str) -> dict[str, Any]:
    first = row.get("first_name") or ""
    last = row.get("last_name") or ""
    full = " ".join(p for p in (first, last) if p)
    confidence = row.get("confidence")
    return enrich_person(
        source_provider=source_provider,
        first_name=first,
        last_name=last,
        full_name=full,
        title=row.get("position") or "",
        email=normalize_email(row.get("value") or ""),
        phone=row.get("phone_number") or "",
        linkedin_url=row.get("linkedin") or "",
        confidence=(confidence / 100) if confidence is not None else 0.6,
    )


class HunterProvider:
    name = "hunter"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        key = getattr(self._env, "HUNTER_API_KEY", "") or ""
        return bool(str(key).strip())

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        api_key = (getattr(self._env, "HUNTER_API_KEY", "") or "").strip()
        if not api_key:
            return []
        if not (input.get("domain") or input.get("company_name")):
            return []

        url = build_hunter_domain_search_url(api_key, input)
        res = await fetch(url, method="GET")
        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(
                    f"Hunter search HTTP {res.status}{await error_detail(res, api_key)}",
                    res.status,
                )
            raise RuntimeError(f"Hunter search failed: {res.status}")

        data = await res.json()
        emails = ((data.get("data") or {}).get("emails")) or []
        people = [_map_hunter_row(row, self.name) for row in emails]

        missing = [
            p
            for p in people
            if not normalize_email(p.get("email") or "")
            and (p.get("first_name") or p.get("last_name"))
        ][:2]

        for person in missing:
            found = await self._find_email(api_key, input, person)
            if found:
                person["email"] = found["email"]
                if found.get("confidence") is not None:
                    person["confidence"] = found["confidence"]

        return people

    async def _find_email(
        self, api_key: str, input: dict[str, Any], person: dict[str, Any]
    ) -> dict[str, Any] | None:
        params: dict[str, str] = {"api_key": api_key}
        if input.get("domain"):
            params["domain"] = str(input["domain"])
        if input.get("company_name"):
            params["company"] = str(input["company_name"])
        if person.get("first_name"):
            params["first_name"] = str(person["first_name"])
        if person.get("last_name"):
            params["last_name"] = str(person["last_name"])

        url = f"https://api.hunter.io/v2/email-finder?{urlencode(params)}"
        res = await fetch(url, method="GET")
        if not (200 <= res.status < 300):
            if is_rotate_status(res.status):
                raise ProviderRotateError(
                    f"Hunter email-finder HTTP {res.status}", res.status
                )
            return None

        data = await res.json()
        payload = data.get("data") or {}
        email = normalize_email(payload.get("email") or "")
        if not email:
            return None
        score = payload.get("score")
        return {
            "email": email,
            "confidence": (score / 100) if score is not None else None,
        }
