"""Google Business Profile claim-status detection for Scout.

Ported from `scout-legacy/apps/api/src/providers/discovery/gbp-claim.ts`
— logic only, not syntax. `parse_gbp_claim_html`/`maps_place_url` are pure
regex/string functions; `scrape_gbp_claim_status` needs real outbound HTTP
and uses `workers.fetch` (this Pyodide Worker runtime can't use `httpx` or
any socket-based client — see repo-wide constraint).

KNOWN GAP vs. the TS source: `scrapeGbpClaimStatus` wraps its fetch in an
`AbortController` + `setTimeout(12_000)` client-side timeout. Building the
equivalent here would require `js.AbortController`/`js.setTimeout` directly
(Pyodide's `pyfetch` does accept a `signal` kwarg per
`.venv-workers/.../pyodide/http.py::pyfetch`), but `js` only exists inside
an actual Pyodide/Workers runtime, not plain CPython — importing it at
module level would break the `tests/scout/conftest.py` fake-`workers`-module
test strategy used everywhere else in this repo for Workers-bound code
(see `tests/knowledge/conftest.py`). No client-side request timeout is
enforced here; flagged for verification against a real deploy (Cloudflare
Workers' own platform-level request timeout still applies regardless).
"""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from workers import fetch

from neocortex.obs import error_text
from neocortex.scout.ssrf import SsrfError, assert_safe_url

_CLAIM_PATTERNS = [
    re.compile(r"claim this business", re.IGNORECASE),
    re.compile(r"own this business", re.IGNORECASE),
    re.compile(r"claim your business", re.IGNORECASE),
    re.compile(r"add your business", re.IGNORECASE),
]

_CLAIMED_PATTERNS = [
    re.compile(r"verified business", re.IGNORECASE),
    re.compile(r"google.?guaranteed", re.IGNORECASE),
    re.compile(r'"isClaimed"\s*:\s*true', re.IGNORECASE),
    re.compile(r'"claimed"\s*:\s*true', re.IGNORECASE),
    re.compile(r"owner.?response", re.IGNORECASE),
    re.compile(r"managed by the owner", re.IGNORECASE),
]


def parse_gbp_claim_html(html: str) -> dict:
    """Port of `parseGbpClaimHtml`: best-effort parse of public Maps HTML
    (or embedded JSON) for claim cues. Maps markup changes often — treat
    misses as `"unknown"`, same as the TS original.
    """
    sample = html[:500_000]

    for pattern in _CLAIM_PATTERNS:
        match = pattern.search(sample)
        if match:
            return {"status": "unclaimed", "snippet": match.group(0)[:120]}

    for pattern in _CLAIMED_PATTERNS:
        match = pattern.search(sample)
        if match:
            return {"status": "claimed", "snippet": match.group(0)[:120]}

    return {"status": "unknown", "snippet": ""}


def infer_claim_from_places_signals(
    *,
    review_count: int = 0,
    photo_count: int = 0,
    has_website: bool = False,
    rating: float = 0,
) -> dict:
    """Port of `inferClaimFromPlacesSignals`: Places-field heuristic for
    when the Maps HTML scrape is rate-limited.

    Deviation from the TS source: returns `{}` (falsy, empty dict) instead
    of `null` when there's no heuristic match, so callers can do
    `if heuristic:` directly.
    """
    if review_count >= 1 and (photo_count >= 1 or has_website) and rating > 0:
        return {"status": "claimed", "snippet": "heuristic_reviews_photos"}
    return {}


def _is_google_maps_host(hostname: str) -> bool:
    host = hostname.lower()
    return host == "google.com" or host.endswith(".google.com")


def maps_place_url(place_id: str, maps_uri: str = "") -> str:
    """Port of `mapsPlaceUrl`.

    Prefers the constructed `place_id` Maps URL unless `maps_uri` passes
    `assert_safe_url` and its hostname is `google.com` or `*.google.com`.
    """
    place_id_part = place_id.removeprefix("places/")
    constructed = f"https://www.google.com/maps/place/?q=place_id:{place_id_part}"
    if not maps_uri:
        return constructed
    try:
        safe = assert_safe_url(maps_uri)
    except SsrfError:
        return constructed
    host = urlsplit(safe).hostname or ""
    return safe if _is_google_maps_host(host) else constructed


async def scrape_gbp_claim_status(place_id: str, maps_uri: str = "", retries: int = 2) -> dict:
    """Port of `scrapeGbpClaimStatus`. Returns the same shape as
    `parse_gbp_claim_html`. Retries on HTTP 429/503 and on fetch
    exceptions, same backoff schedule as the TS original (`1500ms *
    attempt` for rate limits, `1000ms * attempt` for other failures).

    See the module docstring for the one known deviation (no client-side
    request timeout).
    """
    url = maps_place_url(place_id, maps_uri)
    try:
        url = assert_safe_url(url)
    except SsrfError:
        return {"status": "unknown", "snippet": "ssrf_blocked"}

    for attempt in range(retries + 1):
        try:
            response = await fetch(
                url,
                method="GET",
                redirect="follow",
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
                    ),
                },
            )

            if response.status in (429, 503):
                if attempt < retries:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                return {"status": "unknown", "snippet": f"http_{response.status}"}

            if not (200 <= response.status < 300):
                return {"status": "unknown", "snippet": f"http_{response.status}"}

            html = await response.text()
            return parse_gbp_claim_html(html)
        except Exception as exc:  # noqa: BLE001 - same blanket catch as the TS original
            if attempt < retries:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            return {"status": "unknown", "snippet": error_text(exc)[:120] or "fetch_failed"}

    return {"status": "unknown", "snippet": "exhausted_retries"}
