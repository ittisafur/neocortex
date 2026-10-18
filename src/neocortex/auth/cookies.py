"""Cookie helpers — pure stdlib, no I/O, no `workers`/`js` imports.

See `neocortex.auth` package docstring for why this stays stdlib-only.
"""

from __future__ import annotations


def parse_cookie_header(header: str | None) -> dict[str, str]:
    """Parse a `Cookie` request header into a `{name: value}` dict.

    Tolerant of edge cases: `None`/empty input returns `{}`; malformed
    segments (no `=`, blank names) are skipped rather than raising; later
    duplicate names win (matches how browsers typically send repeats).
    """
    if not header:
        return {}

    cookies: dict[str, str] = {}
    for part in header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        cookies[name] = value
    return cookies


def build_set_cookie(
    name: str,
    value: str,
    max_age_seconds: int,
    secure: bool = True,
) -> str:
    """Build a `Set-Cookie` header value.

    Always HttpOnly, SameSite=Lax, Path=/. Pass `max_age_seconds=0` to clear
    the cookie.
    """
    parts = [f"{name}={value}", "Path=/", f"Max-Age={max_age_seconds}", "HttpOnly", "SameSite=Lax"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)
