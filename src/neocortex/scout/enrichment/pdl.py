"""People Data Labs person search finder.

Ported from `scout-legacy/apps/api/src/providers/enrichment/pdl-provider.ts`.

Outbound HTTP via `workers.fetch`. Client-side AbortSignal timeout from the
TS port is skipped (Workers platform timeout applies) — see
`neocortex.scout.enrichment.types` module docstring.
"""

from __future__ import annotations

import json
from typing import Any

from workers import fetch

from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    enrich_person,
    error_detail,
    normalize_email,
)


def _text(value: Any) -> str:
    """On the free plan PDL sends `true` in place of a contact detail it has
    but won't show; only real text is a value."""
    return value if isinstance(value, str) else ""


class PdlProvider:
    name = "pdl"

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        key = getattr(self._env, "PDL_API_KEY", "") or ""
        return bool(str(key).strip())

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        api_key = (getattr(self._env, "PDL_API_KEY", "") or "").strip()
        domain = (input.get("domain") or "").strip()
        if not api_key or not domain:
            return []

        must: list[dict[str, Any]] = [
            {"term": {"job_company_website": domain.lower()}},
        ]

        titles = list(input.get("titles") or [])
        if titles:
            # No `minimum_should_match`: PDL's query allowlist omits it, and a
            # `bool` holding only `should` already requires one match.
            must.append(
                {
                    "bool": {
                        "should": [
                            {"match_phrase": {"job_title": title}}
                            for title in titles[:8]
                        ]
                    }
                }
            )

        res = await fetch(
            "https://api.peopledatalabs.com/v5/person/search",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": api_key,
            },
            body=json.dumps({"query": {"bool": {"must": must}}, "size": 5}),
        )

        if not (200 <= res.status < 300):
            if res.status == 404:  # PDL's "no matching people"
                return []
            raise ProviderRotateError(
                f"PDL search HTTP {res.status}{await error_detail(res, api_key)}",
                res.status,
            )

        data = await res.json()
        rows = data.get("data") or []
        return [
            enrich_person(
                source_provider=self.name,
                full_name=_text(row.get("full_name")),
                first_name=_text(row.get("first_name")),
                last_name=_text(row.get("last_name")),
                title=_text(row.get("job_title")),
                email=normalize_email(_text(row.get("work_email"))),
                phone=_text(row.get("mobile_phone")),
                linkedin_url=_text(row.get("linkedin_url")),
                confidence=0.65,
            )
            for row in rows
        ]
