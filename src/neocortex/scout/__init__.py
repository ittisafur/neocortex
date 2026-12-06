"""Scout vertical: lead discovery, website research, and transparent scoring.

Ported from the legacy Scout app (`apps/api/src/{lib,services,providers/discovery}`
in the TypeScript `lead-gen` monorepo) — logic only, not syntax, adapted to
this repo's conventions. See each module's docstring for its specific TS
source file and any deliberate deviations (this repo never stores `None` as
a "no value" sentinel for D1-bound fields; TS `null` becomes `""`/`0`/`[]`/
`{}` throughout, except where explicitly noted as a function *parameter*).

Only `src/neocortex/scout/{normalize,ssrf,dedupe,website_signals,
deterministic_scores,scoring,gbp_claim,website_fetcher}.py` and
`src/neocortex/scout/providers/*` live here. `discovery.py`, `research.py`,
and `routes.py` are owned by a parallel piece of work that imports from
these modules by the exact names/signatures documented in each.
"""
