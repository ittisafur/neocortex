"""SSRF guard for outbound fetches the Scout vertical makes on a lead's
behalf (website research, GBP claim scraping).

Ported from `scout-legacy/apps/api/src/lib/ssrf.ts` — logic only, not
syntax. The TS version builds on the WHATWG `URL` class; this port uses
`urllib.parse.urlsplit`/`urlunsplit` instead (per repo constraints: stdlib
only, no HTTP/URL polyfills) and replicates the exact same hostname/IP
*string* checks — no real DNS resolution happens here, same as the TS
original (a hostname that merely *looks* like `localhost` or a private IP
literal is blocked; a public-looking hostname that happens to resolve to a
private IP at fetch time is NOT caught here, same gap the TS version has).

DNS rebinding after resolve is NOT covered on Workers: this guard only
inspects the URL string before fetch. A hostname that looks public here
can still resolve to a private/metadata address at request time.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit, urlunsplit

_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_SIXTO4 = ipaddress.IPv6Network("2002::/16")

BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.google",
}


def _is_private_ipv4(hostname: str) -> bool:
    parts = hostname.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b, c, d = (int(p) for p in parts)
    except ValueError:
        return False
    if not all(0 <= n <= 255 for n in (a, b, c, d)):
        return False
    if a in (0, 10, 127):
        return True
    if a == 169 and b == 254:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    if a == 100 and 64 <= b <= 127:  # CGNAT
        return True
    return False


def _literal_ip(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        return None


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    mapped = ip.ipv4_mapped
    if mapped is not None:
        return mapped
    packed = int(ip)
    # Deprecated IPv4-compatible form ::a.b.c.d, excluding :: and ::1.
    if 1 < packed < 2**32:
        return ipaddress.IPv4Address(packed)
    if ip in _NAT64:
        return ipaddress.IPv4Address(packed & 0xFFFFFFFF)
    if ip in _SIXTO4:
        return ipaddress.IPv4Address((packed >> 80) & 0xFFFFFFFF)
    return None


def _is_private_ipv6(hostname: str) -> bool:
    parsed = _literal_ip(hostname)
    if isinstance(parsed, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(parsed)
        if embedded is not None:
            return _is_private_ipv4(str(embedded))
        # Unspecified (::), loopback, ULA, link-local, NAT64-local, Teredo, reserved.
        return not parsed.is_global or parsed.is_reserved or parsed.is_multicast
    h = hostname.lower()
    return (
        h in ("::1", "0:0:0:0:0:0:0:1")
        or h.startswith("fc")
        or h.startswith("fd")
        or h.startswith("fe80")
    )


def _looks_like_unusual_ip(hostname: str) -> bool:
    """Cheap reject for integer / odd-form IP hostnames browsers still fetch.

    Catches decimal (2130706433), hex (0x7f000001), short dotted (127.1),
    and leading-zero / octal-ish quads (0177.0.0.1). Not a full IP parser.
    """
    if hostname.isdigit() or hostname.lower().startswith("0x"):
        return True
    parts = hostname.split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return False
    if len(parts) != 4:
        return True
    return any(len(p) > 1 and p.startswith("0") for p in parts)


class SsrfError(Exception):
    """Raised by `assert_safe_url` for any blocked/invalid target URL."""


def assert_safe_url(raw: str) -> str:
    """Port of `assertSafeUrl`. Validates `raw` and returns it back as a
    normalized URL string (scheme + hostname lowercased) instead of the TS
    version's `URL` object — callers that need the parsed pieces (origin,
    path, ...) should re-parse the returned string with `urlsplit` rather
    than relying on object identity with whatever was passed in.

    DNS rebinding after resolve is NOT covered on Workers.
    """
    try:
        parsed = urlsplit(raw)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        # `urlsplit` itself rarely raises, but `.port` raises `ValueError`
        # for a non-numeric/out-of-range port — this is the closest
        # equivalent to the TS `new URL(raw)` constructor throwing.
        raise SsrfError("Invalid URL") from exc

    if parsed.scheme not in ("http", "https"):
        raise SsrfError("Only http/https URLs are allowed")

    if parsed.username is not None or parsed.password is not None:
        raise SsrfError("URLs with userinfo are not allowed")

    hostname = (hostname or "").lower()
    if not hostname:
        raise SsrfError("Missing hostname")
    if hostname in BLOCKED_HOSTNAMES:
        raise SsrfError(f"Blocked hostname: {hostname}")
    if hostname.endswith(".local") or hostname.endswith(".internal"):
        raise SsrfError(f"Blocked hostname suffix: {hostname}")
    if _is_private_ipv4(hostname) or _is_private_ipv6(hostname):
        raise SsrfError(f"Blocked private/metadata IP: {hostname}")
    if _looks_like_unusual_ip(hostname):
        raise SsrfError(f"Blocked unusual IP hostname: {hostname}")

    host_for_netloc = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host_for_netloc}:{port}" if port is not None else host_for_netloc

    return urlunsplit((parsed.scheme.lower(), netloc, parsed.path, parsed.query, parsed.fragment))


def is_safe_url(raw: str) -> bool:
    """Port of `isSafeUrl`."""
    try:
        assert_safe_url(raw)
        return True
    except SsrfError:
        return False
