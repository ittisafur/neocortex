"""Pure, dependency-free types for LLM provider routing.

Stdlib-only (`dataclasses`, `enum`). No `workers`/`js` imports — must be
directly importable and testable under plain CPython. See the package
docstring in `neocortex.llm.__init__` for why this constraint exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Tier(str, Enum):
    """Quality/cost tier for a provider plan, ordered cheapest-first.

    Ordering (for `quality_floor` filtering and `next_tier` degradation):
    NONE < FREE < CHEAP.
    """

    NONE = "none"  # deterministic / no model at all
    FREE = "free"  # Workers AI free allocation, OpenRouter :free models, local Ollama
    CHEAP = "cheap"  # DeepSeek, Gemini Flash


# Explicit ordinal ordering for Tier, since str-backed Enum members compare
# by identity/equality only (not by declaration order) once mixed into
# str. Keep this in sync with the `Tier` member list above. Public (no
# leading underscore) because `router.py` needs it for quality-floor
# filtering and `next_tier` degradation.
TIER_ORDER: dict[Tier, int] = {
    Tier.NONE: 0,
    Tier.FREE: 1,
    Tier.CHEAP: 2,
}


@dataclass(frozen=True)
class ProviderPlan:
    """One entry in a task's ordered fallback chain."""

    tier: Tier
    provider: str  # e.g. "workers-ai", "openrouter", "deepseek", "gemini"
    model: str  # e.g. "@cf/baai/bge-m3", "deepseek/deepseek-chat-v3:free"
    daily_cap_credits: float | None  # None = unlimited / not tracked
