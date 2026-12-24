"""Visible website text for lead briefs.

Stdlib only. Research stores the result in `signals_json.page_text`.
Nav, scripts, cookie banners and blocks repeated across pages are dropped.
Emails and phone numbers are removed. Home and about pages come first.
"""

from __future__ import annotations

import html
import re
from typing import Any

PAGE_CHAR_LIMIT = 1500
TOTAL_CHAR_LIMIT = 5000

_SCRIPT_RE = re.compile(r"<script[\s\S]*?</script>", re.I)
_STYLE_RE = re.compile(r"<style[\s\S]*?</style>", re.I)
_NOSCRIPT_RE = re.compile(r"<noscript[\s\S]*?</noscript>", re.I)
_SVG_RE = re.compile(r"<svg[\s\S]*?</svg>", re.I)
_NAV_RE = re.compile(r"<nav\b[\s\S]*?</nav>", re.I)
_HEADER_RE = re.compile(r"<header\b[\s\S]*?</header>", re.I)
_FOOTER_RE = re.compile(r"<footer\b[\s\S]*?</footer>", re.I)
_COOKIE_BLOCK_RE = re.compile(
    r"<(?P<tag>div|section|aside|dialog)[^>]*(?:cookie|consent|gdpr|ccpa)[^>]*>"
    r"[\s\S]*?</(?P=tag)>",
    re.I,
)
_TAG_RE = re.compile(r"<[^>]+>")
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}"
)
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_WS_RE = re.compile(r"\s+")

_HOME_PATHS = frozenset({"", "/", "/index", "/index.html", "/home"})
_ABOUT_HINTS = ("/about", "/our-story", "/company", "/who-we-are")


def _page_rank(path: str) -> tuple[int, str]:
    raw = (path or "/").strip() or "/"
    low = raw.lower().rstrip("/") or "/"
    if raw in _HOME_PATHS or low in {"/", "/index", "/index.html", "/home"}:
        return (0, raw)
    if any(hint in low for hint in _ABOUT_HINTS):
        return (1, raw)
    return (2, raw)


def _strip_chrome(raw_html: str) -> str:
    text = raw_html or ""
    text = _SCRIPT_RE.sub(" ", text)
    text = _STYLE_RE.sub(" ", text)
    text = _NOSCRIPT_RE.sub(" ", text)
    text = _SVG_RE.sub(" ", text)
    text = _COOKIE_BLOCK_RE.sub(" ", text)
    text = _NAV_RE.sub(" ", text)
    text = _HEADER_RE.sub(" ", text)
    text = _FOOTER_RE.sub(" ", text)
    return text


def _visible_text(raw_html: str) -> str:
    stripped = _TAG_RE.sub(" ", _strip_chrome(raw_html))
    unescaped = html.unescape(stripped)
    cleaned = _EMAIL_RE.sub(" ", unescaped)
    cleaned = _PHONE_RE.sub(
        lambda m: m.group(0) if len(re.sub(r"\D", "", m.group(0))) < 7 else " ",
        cleaned,
    )
    return _WS_RE.sub(" ", cleaned).strip()


def _lines(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\s{2,}", text)
    out: list[str] = []
    for part in parts:
        line = part.strip()
        if len(line) >= 3:
            out.append(line)
    return out or ([text] if text else [])


def extract_page_text(pages: list[dict[str, Any]]) -> dict[str, str]:
    """Return `{path: visible text}` for up to the research pages.

    Home and about pages are kept first. Each page is capped near 1,500
    characters and the combined text near 5,000.
    """
    extracted: list[tuple[str, str]] = []
    for page in pages or []:
        if not isinstance(page, dict):
            continue
        raw = page.get("html") or ""
        if not str(raw).strip():
            continue
        path = str(page.get("path") or "/")
        text = _visible_text(str(raw))
        if text:
            extracted.append((path, text))

    extracted.sort(key=lambda item: _page_rank(item[0]))

    per_page_lines: list[tuple[str, list[str], str]] = []
    for path, text in extracted:
        per_page_lines.append((path, _lines(text), text.lower()))

    def _is_repeated(path: str, line: str) -> bool:
        key = line.lower()
        if len(extracted) < 2 or len(key) < 12:
            return False
        hits = sum(1 for other_path, _lines_, blob in per_page_lines if key in blob)
        return hits >= 2

    result: dict[str, str] = {}
    total = 0
    for path, lines, _blob in per_page_lines:
        kept = [line for line in lines if not _is_repeated(path, line)]
        text = " ".join(kept).strip()
        if not text:
            continue
        if len(text) > PAGE_CHAR_LIMIT:
            text = text[:PAGE_CHAR_LIMIT].rsplit(" ", 1)[0].strip() or text[:PAGE_CHAR_LIMIT]
        remain = TOTAL_CHAR_LIMIT - total
        if remain <= 0:
            break
        if len(text) > remain:
            text = text[:remain].rsplit(" ", 1)[0].strip() or text[:remain]
        if not text:
            continue
        result[path] = text
        total += len(text)
    return result


def page_fact_id(path: str) -> str:
    """Stable fact id for a research path: `/` -> `page.home`."""
    raw = (path or "/").strip() or "/"
    low = raw.lower().rstrip("/") or "/"
    if raw in _HOME_PATHS or low in {"/", "/index", "/index.html", "/home"}:
        return "page.home"
    slug = low.lstrip("/").replace("/", ".")
    slug = re.sub(r"[^a-z0-9._-]+", "", slug) or "page"
    if slug.startswith("about"):
        return "page.about"
    return f"page.{slug}"
