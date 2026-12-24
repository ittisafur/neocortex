"""Read JavaScript-only business websites through Firecrawl.

Used when our own fetcher got nothing readable from a homepage. Never used to
get past a site that refuses bots: `needs_browser` says no to those, and the
scrape identifies itself as a bot, obeys robots.txt and uses the basic proxy.

https://docs.firecrawl.dev/api-reference/endpoint/scrape
"""

from __future__ import annotations

import asyncio
import json
import re
from html import unescape
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from workers import fetch

from neocortex.obs import log_error
from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.free_tier import secret, spend
from neocortex.scout.pipeline_schemas import (
    FIRECRAWL_ADAPTER,
    FIRECRAWL_META_ADAPTER,
    FIRECRAWL_PAGE_ADAPTER,
)
from neocortex.scout.ssrf import assert_safe_url, is_safe_url
from neocortex.scout.website_fetcher import MAX_BYTES, looks_like_html, robots_allow

_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
_TIMEOUT_MS = 30_000

# Our own fetcher's user agent, Firecrawl's, and everyone.
_ROBOTS_AGENTS = ("NeocortexScoutBot", "FirecrawlAgent", "*")

# Social profiles say nothing at the domain root, and Firecrawl bills several
# credits for most of these.
_SOCIAL_HOSTS = (
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "tiktok.com",
    "twitter.com",
    "x.com",
)

# `fetch_website` keeps only the message of an `SsrfError`.
_NOT_NETWORK_RE = re.compile(
    r"^(Blocked |Invalid URL|Only http/https|URLs with userinfo|Missing hostname"
    r"|Too many redirects)"
)

# An unclosed element runs to the end of the page, as in a browser. That also
# keeps these patterns linear on hostile input.
_HIDDEN_RE = re.compile(
    r"<!--[\s\S]*?(?:-->|\Z)"
    r"|<(script|style|noscript|template|svg|title)(?=[\s/>])[\s\S]*?(?:</\1\s*>|\Z)",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]*(?:>|\Z)")
_SCRIPT_RE = re.compile(r"<script[\s>]", re.IGNORECASE)
_CONTENT_TAG_RE = re.compile(
    r"<(?:a|img|picture|video|iframe|form|table|p|h[1-6])[\s>]", re.IGNORECASE
)
_EMPTY_MOUNT_RE = re.compile(
    r"<(?:div|main)\s[^>]{0,300}?\bid=[\"']?(?:root|app|__next|__nuxt|___gatsby|q-app)\b"
    r"[^>]{0,300}>\s*</|<app-root[^>]{0,300}>\s*</",
    re.IGNORECASE,
)
_SHELL_CHARS = 50
_EMPTY_MOUNT_CHARS = 200

_CHALLENGE_RE = re.compile(
    r"<title[^>]{0,200}>\s*(?:just a moment|attention required! \| cloudflare)"
    r"|_cf_chl_opt|cf-browser-verification",
    re.IGNORECASE,
)
# Ordinary pages mention these too, so they only count on a near-empty page.
_CHALLENGE_HINT_RE = re.compile(
    r"captcha-delivery\.com|px-captcha|sgcaptcha|_incapsula_resource|awswafcookiedomainlist"
    r"|checking your browser|verify(?:ing)? (?:that )?you are (?:a )?human"
    r"|(?:not|are you) a robot|unusual traffic|access denied"
    r"|enable javascript and cookies to continue",
    re.IGNORECASE,
)
_CHALLENGE_CHARS = 600

_HREF_RE = re.compile(r"<a\s[^>]{0,300}?\bhref=[\"']([^\"'<>]{1,500})[\"']", re.IGNORECASE)
_CONTACT_PATH_RE = re.compile(
    r"/(?:contacts?|contact[-_]?(?:us|me)|contacto|contato|kontakt|get-in-touch)"
    r"(?:\.[a-z]{2,5})?/?$",
    re.IGNORECASE,
)


def _visible_text(html: str) -> str:
    return " ".join(unescape(_TAG_RE.sub(" ", _HIDDEN_RE.sub(" ", html))).split())


def is_js_shell(html: str) -> bool:
    """True when a page needs JavaScript to show anything. A short static page
    has links, images, headings or paragraphs, and is not a shell."""
    if not _SCRIPT_RE.search(html):
        return False
    text = _visible_text(html)
    if len(text) < _EMPTY_MOUNT_CHARS and _EMPTY_MOUNT_RE.search(html):
        return True
    return len(text) < _SHELL_CHARS and not _CONTENT_TAG_RE.search(_HIDDEN_RE.sub(" ", html))


def _is_challenge(html: str) -> bool:
    if _CHALLENGE_RE.search(html):
        return True
    return bool(_CHALLENGE_HINT_RE.search(html)) and len(_visible_text(html)) < _CHALLENGE_CHARS


def _robots_disallow(robots_txt: str) -> bool:
    return not all(robots_allow(robots_txt, agent, "/") for agent in _ROBOTS_AGENTS)


def needs_browser(fetched: dict) -> bool:
    """Whether `fetch_website`'s result is worth a paid browser scrape: the
    homepage failed or is an empty JavaScript shell, and nothing says the site
    refuses automated visitors."""
    pages = fetched.get("pages") or []
    if not pages or _robots_disallow(fetched.get("robots_txt") or ""):
        return False
    home = pages[0]  # `fetch_website` always reads "/" first
    status = int(home.get("status") or 0)
    error = home.get("error") or ""
    html = home.get("html") or ""
    if status == 0:
        return bool(error) and not _NOT_NETWORK_RE.match(error)
    if 500 <= status < 600:
        return "content-type" not in error.lower()
    # Exactly 200: some firewalls send their challenge as an empty 202.
    if status != 200 or error:
        return False
    if not html.strip():
        return True
    return not _is_challenge(html) and is_js_shell(html)


def _same_host(a: str, b: str) -> bool:
    hosts = [(urlsplit(url).hostname or "").lower().removeprefix("www.") for url in (a, b)]
    return bool(hosts[0]) and hosts[0] == hosts[1]


def _contact_link(html: str, base_url: str) -> str:
    """The first same-site contact page the homepage links to, or `""`."""
    for match in _HREF_RE.finditer(html):
        try:
            url = urldefrag(urljoin(base_url, unescape(match.group(1)).strip())).url
            if (
                _CONTACT_PATH_RE.search(urlsplit(url).path)
                and _same_host(url, base_url)
                and is_safe_url(url)
            ):
                return url
        except ValueError:  # malformed href
            continue
    return ""


def _to_page(url: str, data: dict[str, Any]) -> dict[str, Any]:
    """Map a scrape to `website_fetcher`'s page shape. `html` is only set for
    a readable 2xx page; otherwise `error` says why not."""
    page = FIRECRAWL_PAGE_ADAPTER.validate_python(data)
    meta_raw = page.metadata
    meta = (
        FIRECRAWL_META_ADAPTER.validate_python(meta_raw)
        if isinstance(meta_raw, dict)
        else FIRECRAWL_META_ADAPTER.validate_python({})
    )
    status = meta.statusCode
    status = status if type(status) is int else 0
    final_url = meta.url or url
    content_type = meta.contentType
    html = raw = page.rawHtml
    readable = bool(raw.strip()) and not is_js_shell(raw)
    # The docs disagree on whether `rawHtml` is the page before or after its
    # scripts ran. `html` is the rendered page but has no <head> or scripts, so
    # a raw shell is read together with it.
    if not readable:
        rendered = page.html
        readable = bool(_visible_text(rendered))
        html = f"{rendered}\n{raw}"

    error = ""
    if not is_safe_url(final_url):
        final_url, error = url, "Redirected to a blocked URL"
    elif not 200 <= status < 300:
        error = f"HTTP {status}"
    elif content_type and "html" not in content_type.lower():
        error = f"Unsupported content-type: {content_type[:100]}"
    elif _is_challenge(html):
        error = "Site shows a bot challenge"
    elif html.strip() and not looks_like_html(html):
        error = "Not HTML"
    elif not readable:
        error = "No readable content"
    if not error:
        html = html.encode("utf-8", "ignore")[:MAX_BYTES].decode("utf-8", "ignore")
    return {
        "url": url,
        "path": urlsplit(final_url).path or "/",
        "status": status,
        "final_url": final_url,
        "content_type": content_type,
        "html": "" if error else html,
        "error": error,
        "source": "firecrawl",
    }


async def _scrape(env: Any, api_key: str, url: str) -> dict[str, Any]:
    assert_safe_url(url)
    await spend(env, "firecrawl", 1)
    res = await asyncio.wait_for(fetch(
        _SCRAPE_URL,
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        body=json.dumps(
            {
                "url": url,
                "formats": ["rawHtml", "html"],
                "onlyMainContent": False,
                "proxy": "basic",
                # Identify as a bot and let Firecrawl enforce robots.txt.
                "webBotAuth": True,
                "skipTlsVerification": False,
                # No PDF or image parsing, which is billed per page.
                "parsers": [],
                "timeout": _TIMEOUT_MS,
            }
        ),
    ), 60)
    if not (200 <= res.status < 300):
        raise ProviderRotateError(
            f"Firecrawl scrape HTTP {res.status}{await error_detail(res, api_key)}", res.status
        )
    try:
        payload = await res.json()
    except Exception as exc:  # noqa: BLE001
        raise ProviderRotateError("Firecrawl sent an unreadable response") from exc
    if not isinstance(payload, dict):
        data = None
        success = None
    else:
        parsed = FIRECRAWL_ADAPTER.validate_python(payload)
        data = parsed.data
        success = parsed.success
    if not isinstance(data, dict) or success is False:
        raise ProviderRotateError("Firecrawl returned no page")
    return _to_page(url, data)


async def fetch_with_firecrawl(env: Any, website_url: str) -> list[dict]:
    """Scrape the homepage, plus its contact page when it links to one, at one
    credit each. Returns pages like `website_fetcher`'s; a page the site
    refused has an empty `html`."""
    parts = urlsplit(assert_safe_url(website_url))
    host = parts.hostname or ""
    api_key = secret(env, "FIRECRAWL_API_KEY")
    if not api_key or any(host == s or host.endswith("." + s) for s in _SOCIAL_HOSTS):
        return []

    home = await _scrape(env, api_key, f"{parts.scheme}://{parts.netloc}/")
    pages = [home]
    contact_url = _contact_link(home["html"], home["final_url"])
    if contact_url and urlsplit(contact_url).path != home["path"]:
        try:
            pages.append(await _scrape(env, api_key, contact_url))
        except Exception as exc:  # noqa: BLE001 - the homepage alone is still useful
            log_error("firecrawl_contact_page_failed", exc)
    return pages
