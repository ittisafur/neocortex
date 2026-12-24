"""Visible website text for lead briefs.

Stdlib only. Research stores the result in `signals_json.page_text`.
Nav, scripts, cookie banners and blocks repeated across pages are dropped.
Emails and phone numbers are removed. Home and about pages come first.
"""

from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser
from typing import Any

PAGE_CHAR_LIMIT = 1500
TOTAL_CHAR_LIMIT = 5000

# Read at most this much visible text a page: the pages come from strangers.
_READ_CHAR_LIMIT = 12_000
_HTML_CHAR_LIMIT = 500_000

_ALWAYS_SKIP = frozenset({"script", "style", "noscript", "svg", "template", "iframe"})
_CHROME = frozenset({"nav", "header", "footer"})
_COOKIE_TAGS = frozenset({"div", "section", "aside", "dialog"})
_COOKIE_WORDS = ("cookie", "consent", "gdpr", "ccpa")
_INLINE = frozenset({"a", "abbr", "b", "em", "i", "mark", "small", "span", "strong", "sub", "sup", "u"})
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}"
)
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,40}\d")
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


class _ReadEnough(Exception):
    pass


class _TextReader(HTMLParser):
    """One pass over the page: visible text only, one line per block."""

    def __init__(self, *, keep_chrome: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.size = 0
        self._skip = _ALWAYS_SKIP if keep_chrome else _ALWAYS_SKIP | _CHROME
        self._keep_chrome = keep_chrome
        self._skipping = ""
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skipping:
            if tag == self._skipping:
                self._depth += 1
            return
        if tag in self._skip or (not self._keep_chrome and self._is_cookie_box(tag, attrs)):
            self._skipping, self._depth = tag, 1
        elif tag not in _INLINE:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._skipping and tag not in _INLINE:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._skipping:
            if tag == self._skipping:
                self._depth -= 1
                if self._depth == 0:
                    self._skipping = ""
        elif tag not in _INLINE:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        self.parts.append(data[: _READ_CHAR_LIMIT - self.size])
        self.size += len(data)
        if self.size >= _READ_CHAR_LIMIT:
            raise _ReadEnough

    @staticmethod
    def _is_cookie_box(tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag not in _COOKIE_TAGS:
            return False
        return any(word in (value or "")[:300].lower() for _name, value in attrs for word in _COOKIE_WORDS)


def _read(raw_html: str, *, keep_chrome: bool = False) -> str:
    reader = _TextReader(keep_chrome=keep_chrome)
    try:
        reader.feed(raw_html)
        reader.close()
    except _ReadEnough:
        pass
    return "".join(reader.parts)


def _page_lines(raw_html: str) -> list[str]:
    text = _read(raw_html)
    if not text.strip():
        # An unclosed <header> or <nav> swallowed the page.
        text = _read(raw_html, keep_chrome=True)
    text = _EMAIL_RE.sub(" ", text)
    text = _PHONE_RE.sub(
        lambda m: m.group(0) if len(re.sub(r"\D", "", m.group(0))) < 7 else " ", text
    )
    lines: list[str] = []
    for block in text.split("\n"):
        block = _WS_RE.sub(" ", block).strip()
        lines.extend(part for part in re.split(r"(?<=[.!?]) ", block) if part)
    return lines


def extract_page_text(pages: list[dict[str, Any]]) -> dict[str, str]:
    """Return `{path: visible text}` for up to the research pages.

    Home and about pages are kept first. Each page is capped near 1,500
    characters and the combined text near 5,000.
    """
    per_page: list[tuple[str, list[str]]] = []
    for page in pages or []:
        if not isinstance(page, dict) or not str(page.get("html") or "").strip():
            continue
        lines = _page_lines(str(page["html"])[:_HTML_CHAR_LIMIT])
        if lines:
            per_page.append((str(page.get("path") or "/"), lines))
    per_page.sort(key=lambda item: _page_rank(item[0]))

    pages_with = Counter(key for _path, lines in per_page for key in {line.lower() for line in lines})

    def _is_repeated(line: str) -> bool:
        return len(line) >= 12 and pages_with[line.lower()] >= 2

    result: dict[str, str] = {}
    total = 0
    for path, lines in per_page:
        kept = [line for line in lines if not _is_repeated(line)]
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
