"""robots.txt handling in `neocortex.scout.website_fetcher`."""

from __future__ import annotations

import time

import pytest

import neocortex.scout.website_fetcher as website_fetcher
from neocortex.scout.website_fetcher import robots_allow


class _Res:
    def __init__(self, body, content_type):
        self.status, self._body = 200, body
        self.headers = {"content-type": content_type}

    async def text(self):
        return self._body


@pytest.mark.asyncio
async def test_plain_text_robots_is_read_and_obeyed(monkeypatch):
    async def fetch(url, **_kw):
        if url.endswith("/robots.txt"):
            return _Res("User-agent: *\nDisallow: /about\n", "text/plain")
        return _Res("<p>Hi</p>", "text/html")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await website_fetcher.fetch_website("https://acme.example.com")
    paths = [p["path"] for p in fetched["pages"]]
    assert "/about" not in paths
    assert {"/", "/contact"} <= set(paths)
    assert fetched["ssl_enabled"] is True


@pytest.mark.asyncio
async def test_about_us_is_tried_when_about_is_missing(monkeypatch):
    fetched_paths: list[str] = []

    async def fetch(url, **_kw):
        fetched_paths.append(url)
        if url.endswith("/robots.txt"):
            return _Res("", "text/plain")
        if url.endswith("/about"):
            missing = _Res("", "text/html")
            missing.status = 404
            return missing
        if url.endswith("/about-us"):
            return _Res("<html><body>About us</body></html>", "text/html")
        return _Res("<html><body>Hi</body></html>", "text/html")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await website_fetcher.fetch_website("https://acme.example.com")
    paths = [p["path"] for p in fetched["pages"]]
    assert "/about-us" in paths
    about_us = next(p for p in fetched["pages"] if p["path"] == "/about-us")
    assert "About us" in about_us["html"]
    assert any(url.endswith("/about-us") for url in fetched_paths)


@pytest.mark.asyncio
async def test_about_us_is_not_fetched_when_about_succeeds(monkeypatch):
    async def fetch(url, **_kw):
        if url.endswith("/robots.txt"):
            return _Res("", "text/plain")
        return _Res("<html><body>Hi</body></html>", "text/html")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await website_fetcher.fetch_website("https://acme.example.com")
    paths = [p["path"] for p in fetched["pages"]]
    assert "/about" in paths
    assert "/about-us" not in paths


@pytest.mark.asyncio
async def test_ssl_follows_homepage_final_url_when_it_answers(monkeypatch):
    class _Redirect:
        def __init__(self):
            self.status = 301
            self.headers = {"location": "https://acme.example.com/", "content-type": "text/html"}

        async def text(self):
            return ""

    async def fetch(url, **_kw):
        if url.endswith("/robots.txt"):
            return _Res("", "text/plain")
        if url.startswith("http://"):
            return _Redirect()
        return _Res("<p>Hi</p>", "text/html")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await website_fetcher.fetch_website("http://acme.example.com")
    assert fetched["pages"][0]["final_url"].startswith("https://")
    assert fetched["ssl_enabled"] is True


@pytest.mark.asyncio
async def test_ssl_falls_back_to_listed_url_when_homepage_fails(monkeypatch):
    async def fetch(url, **_kw):
        if url.endswith("/robots.txt"):
            return _Res("", "text/plain")
        raise RuntimeError("down")

    monkeypatch.setattr(website_fetcher, "fetch", fetch)
    fetched = await website_fetcher.fetch_website("https://acme.example.com")
    assert fetched["ssl_enabled"] is True
    fetched = await website_fetcher.fetch_website("http://acme.example.com")
    assert fetched["ssl_enabled"] is False


@pytest.mark.parametrize(
    "robots,allowed",
    [
        ("", True),
        ("User-agent: OtherBot\nDisallow: /", True),
        ("User-agent: *\nDisallow: /contact-form-private", True),
        ("User-agent: *\nDisallow: /", False),
        ("User-agent: *\nDisallow: /*", False),
        ("User-agent: *\r\nDisallow: /*\r\n", False),
        ("User-agent: NeocortexScoutBot\nDisallow: /contact", False),
    ],
)
def test_robots_allow(robots, allowed):
    assert robots_allow(robots, "NeocortexScoutBot", "/contact") is allowed


@pytest.mark.parametrize(
    "filler",
    ["\n" * 20_000, "disallow:" + " " * 19_990 + "x", "disallow: " + "*" * 19_980 + "x"],
)
def test_hostile_robots_is_read_quickly(filler):
    started = time.perf_counter()
    robots_allow("User-agent: *\n" + filler, "NeocortexScoutBot", "/contact")
    assert time.perf_counter() - started < 1


@pytest.mark.asyncio
async def test_a_hanging_page_is_given_up_and_the_rest_is_not_tried(monkeypatch):
    import asyncio
    import time

    import neocortex.scout.website_fetcher as fetcher

    asked: list[str] = []

    async def hangs(url, **_options):
        asked.append(url)
        if url.endswith("/robots.txt"):
            raise ValueError("no robots")
        await asyncio.sleep(30)

    monkeypatch.setattr(fetcher, "fetch", hangs)
    monkeypatch.setattr(fetcher, "PAGE_TIMEOUT_SECONDS", 0.05)
    started = time.perf_counter()
    result = await fetcher.fetch_website("https://slow.example/")
    assert time.perf_counter() - started < 2
    assert [page["error"] for page in result["pages"]] == ["Timed out"]
    assert asked == ["https://slow.example/robots.txt", "https://slow.example/"]
