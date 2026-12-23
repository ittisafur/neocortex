"""Scout contact enrichment: finder waterfall + email verifier rotation.

Ported from `scout-legacy/apps/api/src/providers/enrichment/*` — logic
only, not syntax. Outbound HTTP uses `workers.fetch` (never `httpx`).
Person fields are snake_case and never `None` (`""` / `0` instead).
Email statuses are lowercase (`valid`, `invalid`, `catch_all`, …).

AbortController / client-side fetch timeouts from the TS port are skipped
here (same deviation as `website_fetcher` / `gbp_claim`); the Workers
platform timeout still applies.

Nothing is re-exported here: `free_tier` needs `enrichment.types`, and loading
the router along with it would be a circular import.
"""
