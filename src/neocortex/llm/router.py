"""Pure provider-routing logic — no I/O, no `workers`/`js` imports.

Stdlib-only. Directly pytest-testable under plain CPython. See the package
docstring in `neocortex.llm.__init__` for why this constraint exists.

`daily_cap_credits` values below are placeholder operational budgets (an
abstract per-provider "credits" unit — not literal USD), picked to be
conservative and safe to ship with. Tune them once real usage data exists;
nothing in the routing logic depends on their exact magnitude, only on
whether they are `None` (untracked/unlimited) or a float (tracked).
"""

from __future__ import annotations

from neocortex.llm.types import Tier, TIER_ORDER, ProviderPlan

# --- Shared plan building blocks -------------------------------------------
# Defined once so the same (provider, model, cap) triple isn't duplicated —
# and drifts — across multiple task chains.

_RULES = ProviderPlan(
    tier=Tier.NONE,
    provider="rules",
    model="deterministic-scoring",
    daily_cap_credits=None,  # no model call, nothing to cap
)

_WORKERS_AI_LARGE = ProviderPlan(
    tier=Tier.FREE,
    provider="workers-ai",
    model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    daily_cap_credits=1000.0,
)

_WORKERS_AI_SMALL = ProviderPlan(
    tier=Tier.FREE,
    provider="workers-ai",
    model="@cf/meta/llama-3.1-8b-instruct",
    daily_cap_credits=1000.0,
)

# Cheaper Workers AI backup for brief tasks (~150 neurons a lead vs ~800).
_WORKERS_AI_GLM_FLASH = ProviderPlan(
    tier=Tier.FREE,
    provider="workers-ai",
    model="@cf/zai-org/glm-4.7-flash",
    daily_cap_credits=1000.0,
)

_WORKERS_AI_EMBEDDING = ProviderPlan(
    tier=Tier.FREE,
    provider="workers-ai",
    model="@cf/baai/bge-m3",
    daily_cap_credits=1000.0,
)

# Paid DeepSeek via OpenRouter — `:free` slugs are frequently 404/deprecated
# (verified 2026-10-18: deepseek-chat-v3:free unavailable). Override with
# OPENROUTER_MODEL secret/var when you want a different slug.
_OPENROUTER_CHEAP = ProviderPlan(
    tier=Tier.CHEAP,
    provider="openrouter",
    model="deepseek/deepseek-chat-v3",
    daily_cap_credits=200.0,
)

_DEEPSEEK_CHEAP = ProviderPlan(
    tier=Tier.CHEAP,
    provider="deepseek",
    model="deepseek-chat",
    daily_cap_credits=5.0,
)

_GEMINI_FLASH_CHEAP = ProviderPlan(
    tier=Tier.CHEAP,
    provider="gemini",
    model="gemini-2.0-flash",
    daily_cap_credits=5.0,
)

_OPENROUTER_HAIKU = ProviderPlan(
    tier=Tier.CHEAP,
    provider="openrouter",
    model="anthropic/claude-haiku-5.5",
    daily_cap_credits=200.0,
)

_OPENROUTER_DEEPSEEK_V4 = ProviderPlan(
    tier=Tier.CHEAP,
    provider="openrouter",
    model="deepseek/deepseek-v4.1-flash",
    daily_cap_credits=200.0,
)

# OPENROUTER_MODEL still overrides the original text tasks only.
OPENROUTER_MODEL_OVERRIDE_TASKS = frozenset(
    {"classification", "analysis", "dossier", "icp_generation"}
)

_BRIEF_CHAIN = (
    _OPENROUTER_DEEPSEEK_V4,
    _OPENROUTER_HAIKU,
    _WORKERS_AI_GLM_FLASH,
)
# A different model checks the claims than the one that wrote them.
_FACT_CHECK_CHAIN = (
    _OPENROUTER_HAIKU,
    _OPENROUTER_DEEPSEEK_V4,
    _WORKERS_AI_GLM_FLASH,
)

# --- Task registry -----------------------------------------------------------
# Ordered fallback chains, cheapest/fastest tier first. Keep in sync with
# anything `routes.py` needs to enumerate providers for (e.g. the budget
# endpoint lists every distinct non-"rules" provider referenced here).

_REGISTRY: dict[str, tuple[ProviderPlan, ...]] = {
    "embedding": (
        _WORKERS_AI_EMBEDDING,
    ),
    # Text tasks prefer OpenRouter when OPENROUTER_API_KEY is set
    # (`neocortex.llm.complete` skips it cleanly when the key is absent and
    # falls through to Workers AI). Embeddings stay Workers AI only.
    "classification": (
        _RULES,
        _OPENROUTER_CHEAP,
        _WORKERS_AI_SMALL,
        _DEEPSEEK_CHEAP,
    ),
    "analysis": (
        _RULES,
        _OPENROUTER_CHEAP,
        _WORKERS_AI_LARGE,
        _DEEPSEEK_CHEAP,
    ),
    "dossier": (
        _OPENROUTER_CHEAP,
        _WORKERS_AI_LARGE,
        _GEMINI_FLASH_CHEAP,
        _DEEPSEEK_CHEAP,
    ),
    "icp_generation": (
        _OPENROUTER_CHEAP,
        _WORKERS_AI_LARGE,
        _DEEPSEEK_CHEAP,
    ),
    "lead_brief": _BRIEF_CHAIN,
    "pitch": _BRIEF_CHAIN,
    "fact_check": _FACT_CHECK_CHAIN,
}


def route(task: str, quality_floor: Tier = Tier.NONE) -> list[ProviderPlan]:
    """Return the ordered fallback chain for `task`, filtered by `quality_floor`.

    Plans whose tier is strictly below `quality_floor` (per `Tier` ordering
    NONE < FREE < CHEAP) are dropped. Raises `ValueError` for an unknown task.
    """
    try:
        chain = _REGISTRY[task]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise ValueError(f"unknown task {task!r}; known tasks: {known}") from None

    floor_rank = TIER_ORDER[quality_floor]
    return [plan for plan in chain if TIER_ORDER[plan.tier] >= floor_rank]


def known_providers() -> frozenset[str]:
    """Every distinct provider name referenced across the task registry,
    excluding `"rules"` (deterministic — no cost, nothing to budget-track).

    Used by `routes.py` to know which providers to report usage for without
    duplicating the registry's provider list there.
    """
    return frozenset(
        plan.provider
        for chain in _REGISTRY.values()
        for plan in chain
        if plan.provider != "rules"
    )


def next_tier(current: Tier) -> Tier | None:
    """Return the next (more capable/expensive) tier after `current`, or
    `None` if `current` is already the highest tier — used for graceful
    degradation when a provider's daily cap is hit and we need to decide
    whether escalating the quality floor is even possible."""
    ordered = sorted(TIER_ORDER, key=lambda tier: TIER_ORDER[tier])
    idx = ordered.index(current)
    if idx + 1 >= len(ordered):
        return None
    return ordered[idx + 1]
