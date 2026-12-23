"""Local website evidence scraper — no outbound HTTP.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/website-local-provider.ts`.
Pulls emails from the `contact_hits` that `website_signals` extracted
(mailto + visible text), falls back to scanning `evidence` strings, and adds
the optional business phone.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote

from neocortex.scout.enrichment.types import enrich_person, normalize_email

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
MAILTO_RE = re.compile(r"mailto:([^\s\"'?>]+)", re.I)


class WebsiteLocalProvider:
    name = "website"

    def is_configured(self) -> bool:
        return True

    async def find_people(self, input: dict[str, Any]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        emails: set[str] = set()

        # Real addresses captured by website_signals (mailto + visible text).
        for hit in input.get("contact_hits") or []:
            if hit.get("kind") != "email":
                continue
            email = normalize_email(str(hit.get("value") or ""))
            if email:
                emails.add(email)

        # Legacy path: addresses embedded in free-text evidence lines.
        for line in input.get("evidence") or []:
            for match in MAILTO_RE.finditer(line):
                email = normalize_email(unquote(match.group(1) or ""))
                if email:
                    emails.add(email)
            for match in EMAIL_RE.finditer(line):
                email = normalize_email(match.group(0))
                if email:
                    emails.add(email)

        for email in sorted(emails):
            found.append(
                enrich_person(
                    source_provider=self.name,
                    title="Website contact",
                    email=email,
                    confidence=0.55,
                )
            )

        business_phone = input.get("business_phone") or ""
        if business_phone:
            found.append(
                enrich_person(
                    source_provider=self.name,
                    title="Business phone",
                    phone=business_phone,
                    confidence=0.4,
                )
            )

        return found
