"""Research-page fetcher for Scout's website-signals pipeline.

Ported from `scout-legacy/apps/api/src/services/website-fetcher.ts` —
logic only, not syntax. Uses `workers.fetch` for outbound HTTP (this
Pyodide Worker runtime can't use `httpx`/any socket-based client). Routes
every fetch through `neocortex.scout.ssrf.assert_safe_url` first, same as
the TS original, including re-validating each redirect `Location` before
following it.

KNOWN DEVIATIONS vs. the TS source (both flagged for verification against a
real deploy):

1. Byte cap (`MAX_BYTES`): the TS version streams the response body via
   `response.body.getReader()` and stops reading once it has seen
   `MAX_BYTES` raw bytes, so it never buffers more than the cap even for a
   huge response. `workers.Response` (`workers/response.py`, this repo's
   `.venv`) exposes `body` as a raw JS `ReadableStream`, not a Python
   async iterator — there's no documented Python-side streaming reader for
   it in `workers-py`. `_read_limited` here instead awaits the *entire*
   `response.text()` first, then truncates the UTF-8-encoded bytes down to
   `MAX_BYTES` (dropping a partial trailing multi-byte character via
   `errors="ignore"`). This means a response far larger than the cap is
   still fully buffered in memory before being trimmed — an acceptable
   simplification given research pages are small HTML documents in
   practice, but a real behavioral gap from the TS streaming-reader
   approach for pathological responses.
2. Timeout: `asyncio.wait_for` around each page (`PAGE_TIMEOUT_SECONDS`)
   instead of `AbortController`. A site that hangs once is not asked for
   its remaining pages.
"""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urljoin, urlsplit

from workers import fetch

from neocortex.obs import error_text
from neocortex.scout.ssrf import assert_safe_url

MAX_BYTES = 500_000
PAGE_TIMEOUT_SECONDS = 12.0
TIMED_OUT = "Timed out"
MAX_REDIRECTS = 3

RESEARCH_PATHS = ["/", "/about", "/contact", "/services", "/book", "/booking", "/pricing"]


_BOT_NAME = "NeocortexScoutBot"
# Never matches across lines: `\s` would take seconds of CPU on a hostile file
# of blank lines.
_DISALLOW_ALL_RE = re.compile(
    r"^([ \t]*disallow[ \t]*:)[ \t]*/?\*+[ \t]*\r?$", re.IGNORECASE | re.MULTILINE
)
# A real page has a tag. `?` is omitted so `<?php` is not treated as HTML.
_HTML_MARK_RE = re.compile(r"<[A-Za-z!/]")


def looks_like_html(text: str) -> bool:
    """True for sloppy but real HTML. PHP source and other non-HTML text are not."""
    raw = text or ""
    # `<?php` pages often embed tags later; the opening still means source, not a page.
    if raw.lstrip().lower().startswith("<?php"):
        return False
    return bool(_HTML_MARK_RE.search(raw))


def robots_allow(robots_txt: str, agent: str, path: str) -> bool:
    """Whether `robots_txt` lets `agent` read `path`."""
    if not robots_txt.strip():
        return True
    # Imported here: it pulls in the whole of urllib.request.
    from urllib.robotparser import RobotFileParser

    parser = RobotFileParser()
    # Older Pythons read "Disallow: /*" as a literal path.
    parser.parse(_DISALLOW_ALL_RE.sub(r"\1 /", robots_txt.lstrip("\ufeff")).splitlines())
    return parser.can_fetch(agent, path)


async def _fetch_once(url: str):
    """Port of `fetchOnce`: validate, then issue a manual-redirect GET."""
    assert_safe_url(url)
    return await fetch(
        url,
        method="GET",
        redirect="manual",
        headers={
            "User-Agent": f"{_BOT_NAME}/0.1 (+internal research; respectful)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )


async def _read_limited(response) -> str:
    """Port of `readLimited` — see module docstring, deviation 1, for why
    this buffers the full body before truncating instead of streaming."""
    text = await response.text()
    encoded = text.encode("utf-8")
    if len(encoded) <= MAX_BYTES:
        return text
    return encoded[:MAX_BYTES].decode("utf-8", errors="ignore")


async def _fetch_with_redirects(start_url: str, *, allow_text: bool = False) -> dict:
    """Port of `fetchWithRedirects`: follows up to `MAX_REDIRECTS` manual
    redirects, short-circuits on a non-HTML content-type, and converts any
    exception (including a re-validation `SsrfError` on a redirect target)
    into the returned page's `error` field rather than propagating — same
    blanket `catch (error)` behavior as the TS original.
    """
    current = start_url
    path = urlsplit(start_url).path or "/"

    for _attempt in range(MAX_REDIRECTS + 1):
        try:
            response = await asyncio.wait_for(_fetch_once(current), PAGE_TIMEOUT_SECONDS)
            status = response.status

            if 300 <= status < 400:
                location = response.headers.get("location")
                if not location:
                    return {
                        "url": start_url,
                        "path": path,
                        "status": status,
                        "final_url": current,
                        "content_type": response.headers.get("content-type") or "",
                        "html": "",
                        "error": "Redirect without Location",
                    }
                next_url = urljoin(current, location)
                assert_safe_url(next_url)
                current = next_url
                path = urlsplit(next_url).path or "/"
                continue

            content_type = response.headers.get("content-type") or ""
            if (
                content_type
                and "text/html" not in content_type
                and "application/xhtml" not in content_type
                and not (allow_text and "text/plain" in content_type)
            ):
                return {
                    "url": start_url,
                    "path": path,
                    "status": status,
                    "final_url": current,
                    "content_type": content_type,
                    "html": "",
                    "error": f"Unsupported content-type: {content_type}",
                }

            html = ""
            if 200 <= status < 300:
                html = await asyncio.wait_for(_read_limited(response), PAGE_TIMEOUT_SECONDS)
            error = ""
            # 200 with PHP source or plain text is not a readable page.
            if html and not allow_text and not looks_like_html(html):
                html, error = "", "Not HTML"
            return {
                "url": start_url,
                "path": path,
                "status": status,
                "final_url": current,
                "content_type": content_type,
                "html": html,
                "error": error,
            }
        except Exception as exc:  # noqa: BLE001 - surfaced into the page's `error` field
            return {
                "url": start_url,
                "path": path,
                "status": 0,
                "final_url": current,
                "content_type": "",
                "html": "",
                "error": TIMED_OUT if isinstance(exc, TimeoutError) else error_text(exc) or "Fetch failed",
            }

    return {
        "url": start_url,
        "path": path,
        "status": 0,
        "final_url": current,
        "content_type": "",
        "html": "",
        "error": "Too many redirects",
    }


async def fetch_website(website_url: str) -> dict:
    """Port of `fetchWebsite`. Validates `website_url`, fetches
    `/robots.txt` best-effort, then fetches each `RESEARCH_PATHS` entry
    (skipping any path `robots.txt` disallows for our bot).

    Returns `{"origin", "ssl_enabled", "pages", "robots_txt"}`.
    """
    origin_url = urlsplit(assert_safe_url(website_url))
    origin = f"{origin_url.scheme}://{origin_url.netloc}"
    ssl_enabled = origin_url.scheme == "https"

    robots_txt = ""
    try:
        robots = await _fetch_with_redirects(f"{origin}/robots.txt", allow_text=True)
        if 200 <= robots["status"] < 300 and robots["html"]:
            robots_txt = robots["html"][:20_000]
    except Exception:  # noqa: BLE001 - best-effort; robots_txt stays ""
        robots_txt = ""

    pages: list[dict] = []
    for path in RESEARCH_PATHS:
        target = f"{origin}/" if path == "/" else f"{origin}{path}"
        if path != "/" and not robots_allow(robots_txt, _BOT_NAME, path):
            continue
        pages.append(await _fetch_with_redirects(target))
        if pages[-1]["error"] == TIMED_OUT:
            break

    timed_out = bool(pages) and pages[-1]["error"] == TIMED_OUT
    about = next((p for p in pages if p.get("path") == "/about"), None)
    about_ok = bool(
        about
        and 200 <= int(about.get("status") or 0) < 300
        and (about.get("html") or "").strip()
        and not (about.get("error") or "")
    )
    if not timed_out and not about_ok and robots_allow(robots_txt, _BOT_NAME, "/about-us"):
        pages.append(await _fetch_with_redirects(f"{origin}/about-us"))

    homepage = pages[0] if pages else None
    # After redirects the listed URL's scheme can be wrong.
    if homepage and 200 <= int(homepage.get("status") or 0) < 300:
        ssl_enabled = urlsplit(homepage.get("final_url") or "").scheme == "https"

    return {"origin": origin, "ssl_enabled": ssl_enabled, "pages": pages, "robots_txt": robots_txt}
