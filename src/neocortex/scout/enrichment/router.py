"""Enrichment waterfall router: finders then verifier rotation.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/enrichment-router.ts`.

Deviations from the TS source:
  - No `workspace_id` (single-tenant; `provider_usage` has no workspace col).
  - Person / progress fields use snake_case; email statuses lowercase.
  - `record_usage` writes the schema in `0001_init.sql` (id, provider,
    operation, credits_used, estimated_cost_usd, meta_json, created_at) —
    `business_id` lands in `meta_json` since the table has no entity_id.
  - AbortController fetch timeouts skipped (platform timeout applies).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1
from neocortex.scout.enrichment.apollo import ApolloProvider
from neocortex.scout.enrichment.decision_makers import DecisionMakerFinder
from neocortex.scout.enrichment.hunter import HunterProvider
from neocortex.scout.enrichment.millionverifier import MillionVerifierProvider
from neocortex.scout.enrichment.myaddr import MyAddrProvider
from neocortex.scout.enrichment.pdl import PdlProvider
from neocortex.scout.enrichment.provider_throttle import (
    create_provider_throttle,
    provider_kind,
)
from neocortex.scout.enrichment.snov import SnovProvider
from neocortex.scout.enrichment.tomba import TombaProvider
from neocortex.scout.enrichment.treg import TregProvider
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    dedupe_people,
    is_abort_error,
    normalize_email,
)
from neocortex.scout.enrichment.verifalia import VerifaliaProvider
from neocortex.scout.enrichment.website_local import WebsiteLocalProvider
from neocortex.scout.enrichment.zerobounce import ZeroBounceProvider
from neocortex.scout.free_tier import FREE_TIERS, REFUSED, void_rejected

EnrichmentProgressFn = Callable[[dict[str, Any]], Awaitable[None] | None]


def _listed_company(
    provider: str, people: list[dict[str, Any]], known: list[dict[str, Any]]
) -> bool:
    """False when the finder only looked up one person, or searched the web:
    neither says anything about the company's other contacts."""
    if provider == "web_search":
        return False
    known_names = {str(p.get("full_name") or "").lower() for p in known}
    return not any(str(p.get("full_name") or "").lower() in known_names for p in people)


class EnrichmentRouter:
    def __init__(self, env: Any) -> None:
        self._env = env
        self._db = D1(env.DB)
        # Finders that listed the company during this run (even with no
        # results), so contacts they no longer return can be marked stale.
        self.succeeded: set[str] = set()
        self.throttle = create_provider_throttle(env)
        self.finders = [
            WebsiteLocalProvider(),
            # Names the owner; the finders below look up that person's email.
            DecisionMakerFinder(env),
            PdlProvider(env),
            HunterProvider(env),
            TombaProvider(env),
            ApolloProvider(env),
            SnovProvider(env),
            TregProvider(env),
        ]
        self.verifiers = [
            MyAddrProvider(env),
            MillionVerifierProvider(env),
            VerifaliaProvider(env),
            ZeroBounceProvider(env),
        ]

    async def enrich_business(
        self,
        business_id: str,
        input: dict[str, Any],
        on_progress: EnrichmentProgressFn | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        entity_name = input.get("company_name") or ""

        website_only = bool(input.get("website_only"))

        for finder in self.finders:
            if not finder.is_configured():
                continue
            if website_only and provider_kind(finder.name) != "free":
                continue

            if provider_kind(finder.name) != "free":
                gate = await self.throttle.try_acquire(finder.name)
                if not gate.get("allowed"):
                    await self._emit(
                        on_progress,
                        {
                            "stage": "finding_contacts",
                            "provider": finder.name,
                            "entity_name": entity_name,
                            "detail": gate.get("detail") or "",
                            "counts": {
                                "found": len(
                                    [p for p in collected if normalize_email(p.get("email"))]
                                )
                            },
                        },
                    )
                    await self._record_usage(
                        business_id,
                        finder.name,
                        "findPeople",
                        0,
                        {"skipped": True, "reason": gate.get("reason") or ""},
                    )
                    continue

            await self._emit(
                on_progress,
                {
                    "stage": "finding_contacts",
                    "provider": finder.name,
                    "entity_name": entity_name,
                    "detail": f"Finding contacts via {finder.name}",
                    "counts": {
                        "found": len(
                            [p for p in collected if normalize_email(p.get("email"))]
                        )
                    },
                },
            )
            known = [
                p
                for p in collected
                if p.get("full_name") and not normalize_email(p.get("email"))
            ]
            try:
                people = await finder.find_people({**input, "known_people": known})
                if _listed_company(finder.name, people, known):
                    self.succeeded.add(finder.name)
                await self._record_usage(
                    business_id,
                    finder.name,
                    "findPeople",
                    1,
                    {"count": len(people)},
                )
                collected.extend(people)
                await self._emit(
                    on_progress,
                    {
                        "stage": "finding_contacts",
                        "provider": finder.name,
                        "entity_name": entity_name,
                        "detail": f"Found {len(people)} via {finder.name}",
                        "counts": {
                            "found": len(
                                [p for p in collected if normalize_email(p.get("email"))]
                            )
                        },
                    },
                )
                if finder.name != "website" and any(
                    normalize_email(p.get("email")) for p in people
                ):
                    break
            except Exception as error:  # noqa: BLE001 - rotate / continue
                rotate = (
                    isinstance(error, ProviderRotateError)
                    or is_abort_error(error)
                    or (
                        isinstance(error, Exception)
                        and bool(
                            re.search(
                                r"429|402|403|401|400|quota|rate|failed",
                                str(error),
                                re.I,
                            )
                        )
                    )
                )
                if (
                    isinstance(error, ProviderRotateError)
                    and error.status == 429
                ):
                    await self.throttle.mark_cooldown(
                        finder.name, error.retry_after_sec
                    )
                elif (
                    isinstance(error, ProviderRotateError)
                    and error.status in REFUSED
                ):
                    # Bad key or plan: every other lead would fail the same way.
                    await self.throttle.mark_cooldown(finder.name, 3600)
                    await self._void_rejected(finder.name)
                await self._record_usage(
                    business_id,
                    finder.name,
                    "findPeople",
                    0,
                    {
                        "error": str(error),
                        "rotated": rotate,
                    },
                )
                continue

        deduped = dedupe_people(collected)
        verified = 0

        for person in deduped:
            email = normalize_email(person.get("email") or "")
            if not email or website_only:
                continue
            status = await self.verify_with_rotation(
                business_id,
                email,
                entity_name=entity_name,
                counts={
                    "found": len(
                        [p for p in deduped if normalize_email(p.get("email"))]
                    ),
                    "verified": verified,
                },
                on_progress=on_progress,
            )
            person["email_status"] = status
            person["email"] = email
            if status == "valid":
                verified += 1

        found = len([p for p in deduped if normalize_email(p.get("email"))])
        await self._emit(
            on_progress,
            {
                "stage": "enrichment_complete",
                "entity_name": entity_name,
                "detail": (
                    f"{found} contact(s) · {verified} verified"
                    if found > 0
                    else "No contacts found from available providers"
                ),
                "counts": {"found": found, "verified": verified},
                "summary": (
                    f"{found} contacts · {verified} verified"
                    if found > 0
                    else "No contacts found from available providers"
                ),
            },
        )
        return deduped

    async def verify_with_rotation(
        self,
        business_id: str,
        email: str,
        *,
        entity_name: str = "",
        counts: dict[str, int] | None = None,
        on_progress: EnrichmentProgressFn | None = None,
    ) -> str:
        for verifier in self.verifiers:
            if not verifier.is_configured():
                continue

            gate = await self.throttle.try_acquire(verifier.name)
            if not gate.get("allowed"):
                await self._emit(
                    on_progress,
                    {
                        "stage": "verifying_email",
                        "provider": verifier.name,
                        "entity_name": entity_name,
                        "detail": gate.get("detail") or "",
                        "counts": counts or {},
                    },
                )
                await self._record_usage(
                    business_id,
                    verifier.name,
                    "verifyEmail",
                    0,
                    {"skipped": True, "reason": gate.get("reason") or ""},
                )
                continue

            await self._emit(
                on_progress,
                {
                    "stage": "verifying_email",
                    "provider": verifier.name,
                    "entity_name": entity_name,
                    "detail": f"Verifying email via {verifier.name}",
                    "counts": counts or {},
                },
            )
            try:
                status = await verifier.verify_email(email)
                domain_part = email.split("@")[1] if "@" in email else ""
                await self._record_usage(
                    business_id,
                    verifier.name,
                    "verifyEmail",
                    1,
                    {"email_domain": domain_part, "status": status},
                )
                return status
            except Exception as error:  # noqa: BLE001
                rotate = isinstance(error, ProviderRotateError) or is_abort_error(error)
                if (
                    isinstance(error, ProviderRotateError)
                    and error.status == 429
                ):
                    await self.throttle.mark_cooldown(
                        verifier.name, error.retry_after_sec
                    )
                elif (
                    isinstance(error, ProviderRotateError)
                    and error.status in REFUSED
                ):
                    await self.throttle.mark_cooldown(verifier.name, 3600)
                    await self._void_rejected(verifier.name)
                await self._record_usage(
                    business_id,
                    verifier.name,
                    "verifyEmail",
                    0,
                    {"error": str(error), "rotated": rotate},
                )
                if rotate:
                    continue
                return "unknown_provider"
        return "unknown"

    async def _void_rejected(self, provider: str) -> None:
        if provider in FREE_TIERS:
            await void_rejected(self._env, provider)

    async def _record_usage(
        self,
        business_id: str,
        provider: str,
        operation: str,
        credits_used: float,
        metadata: dict[str, Any],
    ) -> None:
        """Insert into `provider_usage` (schema from `0001_init.sql`).

        Table exists without workspace/entity columns — `business_id` is
        stored inside `meta_json`. On any D1 failure, swallow (enrichment
        must not abort solely because usage accounting failed).
        """
        meta = dict(metadata)
        meta["business_id"] = business_id or ""
        row_id = "usage_" + uuid.uuid4().hex
        created_at = datetime.now(timezone.utc).isoformat()
        try:
            await self._db.run(
                """
                INSERT INTO provider_usage
                    (id, provider, operation, credits_used, estimated_cost_usd,
                     meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                row_id,
                provider,
                operation,
                float(credits_used),
                0.0,
                json.dumps(meta),
                created_at,
            )
        except Exception:  # noqa: BLE001 - usage is best-effort
            pass

    @staticmethod
    async def _emit(
        on_progress: EnrichmentProgressFn | None, payload: dict[str, Any]
    ) -> None:
        if on_progress is None:
            return
        result = on_progress(payload)
        if hasattr(result, "__await__"):
            await result  # type: ignore[misc]


def create_enrichment_router(env: Any) -> EnrichmentRouter:
    return EnrichmentRouter(env)


# Module-level convenience matching the task brief signature.
async def enrich_business(
    env: Any,
    business_id: str,
    input: dict[str, Any],
    on_progress: EnrichmentProgressFn | None = None,
) -> list[dict[str, Any]]:
    """`EnrichmentRouter.enrich_business` as a free function."""
    return await EnrichmentRouter(env).enrich_business(
        business_id, input, on_progress=on_progress
    )
