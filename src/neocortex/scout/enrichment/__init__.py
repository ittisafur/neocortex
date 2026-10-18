"""Scout contact enrichment: finder waterfall + email verifier rotation.

Ported from `scout-legacy/apps/api/src/providers/enrichment/*` — logic
only, not syntax. Outbound HTTP uses `workers.fetch` (never `httpx`).
Person fields are snake_case and never `None` (`""` / `0` instead).
Email statuses are lowercase (`valid`, `invalid`, `catch_all`, …).

AbortController / client-side fetch timeouts from the TS port are skipped
here (same deviation as `website_fetcher` / `gbp_claim`); the Workers
platform timeout still applies.
"""

from neocortex.scout.enrichment.router import EnrichmentRouter, create_enrichment_router
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    dedupe_people,
    is_rotate_status,
    normalize_email,
)

__all__ = [
    "EnrichmentRouter",
    "ProviderRotateError",
    "create_enrichment_router",
    "dedupe_people",
    "is_rotate_status",
    "normalize_email",
]
