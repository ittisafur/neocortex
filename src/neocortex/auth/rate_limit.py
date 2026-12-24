"""Login and seed rate limiting via Cloudflare Rate Limiting bindings.

Kept independent of `workers.Response` so a later FastAPI dependency can call
the same helpers. Missing or failing bindings fail open: login must not break
when the limiter is unavailable, but the miss is logged.
"""

from __future__ import annotations

import ipaddress
from typing import Any

from neocortex.auth.roles import normalize_email
from neocortex.obs import log_error, log_event

LOGIN_IP_LIMITER = "LOGIN_IP_LIMITER"
LOGIN_EMAIL_LIMITER = "LOGIN_EMAIL_LIMITER"

LOGIN_IP_PREFIX = "login-ip:"
LOGIN_EMAIL_PREFIX = "login-email:"
SEED_IP_PREFIX = "seed-ip:"

# Cloudflare rate-limit keys are short; cap so a huge email cannot overflow.
MAX_KEY_LENGTH = 256
_UNKNOWN_IP = "unknown"
_CF_CONNECTING_IP = "cf-connecting-ip"


def _header(headers: Any, name: str) -> str:
    if headers is None or not hasattr(headers, "get"):
        return ""
    value = headers.get(name)
    if value:
        return str(value)
    # Plain dicts used in tests are case-sensitive; HTTP header names are not.
    if isinstance(headers, dict):
        wanted = name.lower()
        for key, item in headers.items():
            if str(key).lower() == wanted and item:
                return str(item)
    return ""


def connecting_ip(request: Any) -> str:
    """Client IP from `cf-connecting-ip` only. Never reads `x-forwarded-for`."""
    raw = _header(getattr(request, "headers", None), _CF_CONNECTING_IP).strip()
    if not raw:
        return _UNKNOWN_IP
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return _UNKNOWN_IP
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        addr = mapped
    if isinstance(addr, ipaddress.IPv6Address):
        network = ipaddress.ip_network((addr, 64), strict=False)
        return str(network.network_address)
    return str(addr)


def _cap_key(key: str) -> str:
    if len(key) <= MAX_KEY_LENGTH:
        return key
    return key[:MAX_KEY_LENGTH]


def login_ip_key(request: Any) -> str:
    return _cap_key(LOGIN_IP_PREFIX + connecting_ip(request))


def seed_ip_key(request: Any) -> str:
    return _cap_key(SEED_IP_PREFIX + connecting_ip(request))


def login_email_key(email: str) -> str:
    return _cap_key(LOGIN_EMAIL_PREFIX + normalize_email(email))


def _log_unavailable(binding: str, reason: str) -> None:
    # Never include the limiter key: it holds an IP or an email.
    log_error(
        "login_rate_limit_unavailable",
        RuntimeError(reason),
        binding=binding,
        reason=reason,
    )


async def consume(env: Any, binding_name: str, key: str) -> bool:
    """Return False only when the binding reports this key is over its limit.

    A missing or failing binding allows the request and logs an error event.
    """
    limiter = getattr(env, binding_name, None)
    if limiter is None:
        _log_unavailable(binding_name, "missing")
        return True
    try:
        result = await limiter.limit(key=key)
        success = getattr(result, "success", None)
        if success is None:
            _log_unavailable(binding_name, "failed")
            return True
        return bool(success)
    except Exception:
        _log_unavailable(binding_name, "failed")
        return True


async def login_ip_allowed(request: Any, env: Any) -> bool:
    allowed = await consume(env, LOGIN_IP_LIMITER, login_ip_key(request))
    if not allowed:
        log_event("login_rate_limited", scope="ip")
    return allowed


async def login_email_allowed(env: Any, email: str) -> bool:
    allowed = await consume(env, LOGIN_EMAIL_LIMITER, login_email_key(email))
    if not allowed:
        log_event("login_rate_limited", scope="email")
    return allowed


async def seed_ip_allowed(request: Any, env: Any) -> bool:
    allowed = await consume(env, LOGIN_IP_LIMITER, seed_ip_key(request))
    if not allowed:
        log_event("login_rate_limited", scope="ip")
    return allowed
