"""KV-backed per-provider RPM / daily-cap / cooldown throttle.

Ported from
`scout-legacy/apps/api/src/providers/enrichment/provider-throttle.ts`.
Uses `env.CACHE` (existing KV binding) for counters — same key shapes as
the TS (`rl:{provider}:rpm:…`, `rl:{provider}:day:…`, `rl:{provider}:cooldown`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, TypedDict

ThrottleDenyReason = Literal["rpm", "daily_cap", "cooldown"]
ProviderKind = Literal["finder", "verifier", "ai", "free"]

FINDER_PROVIDERS = frozenset(
    {"pdl", "hunter", "apollo", "snov", "web_search", "tomba", "treg"}
)
VERIFIER_PROVIDERS = frozenset(
    {"myaddr", "millionverifier", "zerobounce", "verifalia"}
)
FREE_PROVIDERS = frozenset({"website"})

DEFAULT_FINDER_RPM = 25
DEFAULT_FINDER_DAY = 200
DEFAULT_VERIFIER_RPM = 30
DEFAULT_VERIFIER_DAY = 500
DEFAULT_AI_RPM = 10
DEFAULT_AI_DAY = 100
DEFAULT_COOLDOWN_SEC = 60


class ThrottleAllowed(TypedDict):
    allowed: Literal[True]


class ThrottleDenied(TypedDict):
    allowed: Literal[False]
    reason: ThrottleDenyReason
    detail: str


ThrottleDecision = ThrottleAllowed | ThrottleDenied


def parse_positive_int(raw: str | None, fallback: int) -> int:
    if raw is None or not str(raw).strip():
        return fallback
    try:
        n = int(str(raw).strip(), 10)
    except (TypeError, ValueError):
        return fallback
    return n if n > 0 else fallback


def provider_kind(provider: str) -> ProviderKind:
    if provider in FREE_PROVIDERS:
        return "free"
    if provider in FINDER_PROVIDERS:
        return "finder"
    if provider in VERIFIER_PROVIDERS:
        return "verifier"
    if provider == "workers_ai":
        return "ai"
    return "finder"


def skip_reason_detail(provider: str, reason: ThrottleDenyReason) -> str:
    if reason == "cooldown":
        return f"Skipped {provider} — rate-limited (cooldown)"
    if reason == "daily_cap":
        return f"Skipped {provider} — daily credit cap reached"
    return f"Skipped {provider} — per-minute rate limit reached"


def utc_minute_key(dt: datetime | None = None) -> str:
    d = dt or datetime.now(timezone.utc)
    return d.strftime("%Y%m%d%H%M")


def utc_day_key(dt: datetime | None = None) -> str:
    d = dt or datetime.now(timezone.utc)
    return d.strftime("%Y%m%d")


async def _kv_get_int(kv: Any, key: str) -> int:
    raw = await kv.get(key)
    if not raw:
        return 0
    try:
        n = int(str(raw), 10)
    except (TypeError, ValueError):
        return 0
    return n if n >= 0 else 0


def campaign_enrich_enqueue_cap(env: Any) -> int:
    """Port of `campaignEnrichEnqueueCap` — default 50."""
    raw = getattr(env, "CAMPAIGN_ENRICH_ENQUEUE_CAP", "") or ""
    return parse_positive_int(str(raw) if raw else None, 50)


class ProviderThrottle:
    def __init__(self, kv: Any, env: Any) -> None:
        self._kv = kv
        self.finder_rpm = parse_positive_int(
            getattr(env, "ENRICH_FINDER_RPM", None), DEFAULT_FINDER_RPM
        )
        self.finder_day = parse_positive_int(
            getattr(env, "ENRICH_FINDER_DAY_CREDITS", None), DEFAULT_FINDER_DAY
        )
        self.verifier_rpm = parse_positive_int(
            getattr(env, "ENRICH_VERIFIER_RPM", None), DEFAULT_VERIFIER_RPM
        )
        self.verifier_day = parse_positive_int(
            getattr(env, "ENRICH_VERIFIER_DAY_CREDITS", None), DEFAULT_VERIFIER_DAY
        )
        self.ai_rpm = parse_positive_int(
            getattr(env, "WORKERS_AI_RPM", None), DEFAULT_AI_RPM
        )
        self.ai_day = parse_positive_int(
            getattr(env, "WORKERS_AI_DAY_CREDITS", None), DEFAULT_AI_DAY
        )

    def limits_for(self, provider: str) -> dict[str, int] | None:
        kind = provider_kind(provider)
        if kind == "free":
            return None
        if kind == "verifier":
            return {"rpm": self.verifier_rpm, "day": self.verifier_day}
        if kind == "ai":
            return {"rpm": self.ai_rpm, "day": self.ai_day}
        return {"rpm": self.finder_rpm, "day": self.finder_day}

    async def try_acquire(self, provider: str, credits: int = 1) -> ThrottleDecision:
        """Best-effort acquire: increments counters when allowed. Free always passes."""
        limits = self.limits_for(provider)
        if limits is None:
            return {"allowed": True}

        cooldown_key = f"rl:{provider}:cooldown"
        cooling = await self._kv.get(cooldown_key)
        if cooling is not None:
            return {
                "allowed": False,
                "reason": "cooldown",
                "detail": skip_reason_detail(provider, "cooldown"),
            }

        day_key = f"rl:{provider}:day:{utc_day_key()}"
        day_count = await _kv_get_int(self._kv, day_key)
        if day_count + credits > limits["day"]:
            return {
                "allowed": False,
                "reason": "daily_cap",
                "detail": skip_reason_detail(provider, "daily_cap"),
            }

        rpm_key = f"rl:{provider}:rpm:{utc_minute_key()}"
        rpm_count = await _kv_get_int(self._kv, rpm_key)
        if rpm_count + credits > limits["rpm"]:
            return {
                "allowed": False,
                "reason": "rpm",
                "detail": skip_reason_detail(provider, "rpm"),
            }

        await self._kv.put(rpm_key, str(rpm_count + credits), expirationTtl=120)
        await self._kv.put(day_key, str(day_count + credits), expirationTtl=172_800)
        return {"allowed": True}

    async def mark_cooldown(self, provider: str, retry_after_sec: int | None = None) -> None:
        if retry_after_sec is not None and retry_after_sec > 0:
            ttl = max(1, min(3600, int(retry_after_sec)))
        else:
            ttl = DEFAULT_COOLDOWN_SEC
        await self._kv.put(f"rl:{provider}:cooldown", "1", expirationTtl=ttl)


def create_provider_throttle(env: Any) -> ProviderThrottle:
    """Build a throttle bound to `env.CACHE`."""
    return ProviderThrottle(env.CACHE, env)


class MemoryKv:
    """In-memory KV stand-in for unit tests (port of `createMemoryKv`)."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[str, float | None]] = {}

    async def get(self, key: str) -> str | None:
        import time

        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and time.time() >= expires_at:
            del self._store[key]
            return None
        return value

    async def put(
        self, key: str, value: str, expirationTtl: int | None = None, **_kwargs: Any
    ) -> None:
        import time

        # Accept both expirationTtl= (Workers KV kwarg) and options dict style.
        expires_at = time.time() + expirationTtl if expirationTtl is not None else None
        self._store[key] = (value, expires_at)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)


def create_memory_kv() -> MemoryKv:
    return MemoryKv()
