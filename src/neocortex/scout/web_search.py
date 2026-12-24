"""One web search over five APIs: Exa, Tavily, Brave, SerpApi, Serper.

`web_search` asks the configured providers in that order and stops at the
first one that answers, so one search is one billed request.
"""

from __future__ import annotations

import asyncio
import html
import json
from typing import Any
from urllib.parse import urlencode, urlsplit

from workers import fetch

from neocortex.obs import error_text
from neocortex.scout.enrichment.provider_throttle import create_provider_throttle
from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.free_tier import is_configured, secret, spend, void_rejected
from neocortex.scout.pipeline_schemas import (
    BRAVE_SEARCH_ADAPTER,
    EXA_SEARCH_ADAPTER,
    SERPAPI_SEARCH_ADAPTER,
    SERPER_SEARCH_ADAPTER,
    TAVILY_SEARCH_ADAPTER,
)

# No provider charges more for ten results than for one; Exa does above ten.
MAX_RESULTS = 10
# Brave allows 75 words and 600 characters, including the `site:` filter.
MAX_QUERY_WORDS = 60
MAX_QUERY_CHARS = 400
MAX_TITLE_CHARS = 300
MAX_SNIPPET_CHARS = 2000
MAX_URL_CHARS = 2000

# `type: lite` costs $4 per 1,000 requests with up to ten results, highlights
# included.
EXA_LITE_USD = 0.004

RATE_LIMIT_COOLDOWN_SEC = 300
ACCOUNT_COOLDOWN_SEC = 3600
_ACCOUNT_STATUSES = frozenset({401, 402, 403})
# Where a provider reports a bad key or a used-up plan with another status.
_EXTRA_ACCOUNT_STATUSES = {"tavily": {432, 433}, "brave": {404, 422}}


def _text(value: Any, limit: int) -> str:
    """Plain text on trimmed lines, ending in "…" when cut; `""` for anything
    but a string."""
    if not isinstance(value, str):
        return ""
    lines = (" ".join(line.split()) for line in html.unescape(value).splitlines())
    text = "\n".join(line for line in lines if line)
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def _is_web_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def _results(rows: Any, url_key: str, snippet_key: str, limit: int) -> list[dict[str, str]]:
    """Map provider rows to `{title, url, snippet}`, skipping malformed ones."""
    found: list[dict[str, str]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        url = row.get(url_key)
        if not isinstance(url, str) or len(url) > MAX_URL_CHARS or not _is_web_url(url):
            continue
        snippet = row.get(snippet_key)
        if isinstance(snippet, list):  # Exa highlights
            snippet = "\n".join(part for part in snippet if isinstance(part, str))
        found.append(
            {
                "title": _text(row.get("title"), MAX_TITLE_CHARS).replace("\n", " "),
                "url": url,
                "snippet": _text(snippet, MAX_SNIPPET_CHARS),
            }
        )
    return found[:limit]


async def _request(
    env: Any, provider: str, credits: float, api_key: str, url: str, **options: Any
) -> dict[str, Any]:
    """Book the credits, send the request and return its JSON object."""
    await spend(env, provider, credits)
    try:
        res = await asyncio.wait_for(fetch(url, **options), 20)
    except Exception as error:  # noqa: BLE001 - JS errors have no common base
        # Not the message: it can quote the URL, which holds SerpApi's key.
        raise ProviderRotateError(
            f"{provider} request failed ({type(error).__name__})"
        ) from None
    if not (200 <= res.status < 300):
        raise ProviderRotateError(
            f"{provider} HTTP {res.status}{await error_detail(res, api_key)}", res.status
        )
    try:
        data = await res.json()
    except Exception:  # noqa: BLE001
        raise ProviderRotateError(f"{provider} sent an unreadable response") from None
    if not isinstance(data, dict):
        raise ProviderRotateError(f"{provider} sent an unexpected response")
    adapters = {
        "exa": EXA_SEARCH_ADAPTER,
        "tavily": TAVILY_SEARCH_ADAPTER,
        "brave": BRAVE_SEARCH_ADAPTER,
        "serpapi": SERPAPI_SEARCH_ADAPTER,
        "serper": SERPER_SEARCH_ADAPTER,
    }
    return adapters[provider].validate_python(data)


def _with_site(query: str, site: str) -> str:
    return f"{query} site:{site}" if site else query


async def search_exa(env: Any, query: str, limit: int, site: str) -> list[dict[str, str]]:
    key = secret(env, "EXA_API_KEY")
    body: dict[str, Any] = {
        "query": query,
        "type": "lite",
        "numResults": limit,
        "contents": {"highlights": True},
    }
    if site:
        body["includeDomains"] = [site]
    data = await _request(
        env,
        "exa",
        EXA_LITE_USD,
        key,
        "https://api.exa.ai/search",
        method="POST",
        headers={"x-api-key": key, "Content-Type": "application/json"},
        body=json.dumps(body),
    )
    return _results(data.results, "url", "highlights", limit)


async def search_tavily(env: Any, query: str, limit: int, site: str) -> list[dict[str, str]]:
    key = secret(env, "TAVILY_API_KEY")
    body: dict[str, Any] = {
        "query": query,
        # Set explicitly: `advanced` costs two credits.
        "search_depth": "basic",
        "max_results": limit,
    }
    if site:
        body["include_domains"] = [site]
    data = await _request(
        env,
        "tavily",
        1,
        key,
        "https://api.tavily.com/search",
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        body=json.dumps(body),
    )
    return _results(data.results, "url", "content", limit)


async def search_brave(env: Any, query: str, limit: int, site: str) -> list[dict[str, str]]:
    key = secret(env, "BRAVE_API_KEY")
    params = {
        "q": _with_site(query, site),
        "count": str(limit),
        "result_filter": "web",
        "text_decorations": "false",
        # The spell checker would silently search for a different company name.
        "spellcheck": "false",
    }
    data = await _request(
        env,
        "brave",
        1,
        key,
        f"https://api.search.brave.com/res/v1/web/search?{urlencode(params)}",
        method="GET",
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
    )
    web = data.web
    rows = web.results if web is not None else None
    return _results(rows, "url", "description", limit)


async def search_serpapi(env: Any, query: str, limit: int, site: str) -> list[dict[str, str]]:
    key = secret(env, "SERPAPI_API_KEY")
    # SerpApi documents the key as a query parameter only.
    params = {"engine": "google", "q": _with_site(query, site), "api_key": key}
    data = await _request(
        env,
        "serpapi",
        1,
        key,
        f"https://serpapi.com/search.json?{urlencode(params)}",
        method="GET",
    )
    # An empty search is a 200 with an `error` text and no `organic_results`.
    return _results(data.organic_results, "link", "snippet", limit)


async def search_serper(env: Any, query: str, limit: int, site: str) -> list[dict[str, str]]:
    key = secret(env, "SERPER_API_KEY")
    data = await _request(
        env,
        "serper",
        1,
        key,
        "https://google.serper.dev/search",
        method="POST",
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
        body=json.dumps({"q": _with_site(query, site)}),
    )
    return _results(data.organic, "link", "snippet", limit)


# In the order they are tried.
PROVIDERS = {
    "exa": search_exa,
    "tavily": search_tavily,
    "brave": search_brave,
    "serpapi": search_serpapi,
    "serper": search_serper,
}


def any_configured(env: Any) -> bool:
    return any(is_configured(env, name) for name in PROVIDERS)


def _cooldown_seconds(provider: str, status: int | None) -> int:
    """How long to leave a provider alone after an error; 0 for not at all."""
    if status == 429:
        return RATE_LIMIT_COOLDOWN_SEC
    if status in _ACCOUNT_STATUSES or status in _EXTRA_ACCOUNT_STATUSES.get(provider, ()):
        return ACCOUNT_COOLDOWN_SEC
    return 0


async def web_search(
    env: Any, query: str, *, limit: int = 5, site: str = ""
) -> tuple[str, list[dict[str, str]]]:
    """Return (provider, results) from the first provider that answers.

    `site` keeps results to one domain or path, such as `linkedin.com/in`.
    Returns `("", [])` when no provider is configured and raises
    `ProviderRotateError` when every configured one failed.
    """
    query = " ".join(query.split()[:MAX_QUERY_WORDS])[:MAX_QUERY_CHARS].strip()
    configured = [name for name in PROVIDERS if is_configured(env, name)]
    if not query or not configured:
        return "", []
    limit = max(1, min(limit, MAX_RESULTS))
    throttle = create_provider_throttle(env)
    reasons: list[str] = []
    for name in configured:
        gate = await throttle.try_acquire(name)
        if not gate["allowed"]:
            reasons.append(gate["detail"])
            continue
        try:
            return name, await PROVIDERS[name](env, query, limit, site)
        except ProviderRotateError as error:
            reasons.append(error_text(error)[:160])
            cooldown = _cooldown_seconds(name, error.status)
            if cooldown:
                await throttle.mark_cooldown(name, cooldown)
            if cooldown == ACCOUNT_COOLDOWN_SEC:
                await void_rejected(env, name)
    # No status: the caller must not treat one provider's 401 as its own.
    raise ProviderRotateError("Web search failed: " + "; ".join(reasons))
