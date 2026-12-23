"""robots.txt handling in `neocortex.scout.website_fetcher`."""

from __future__ import annotations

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


@pytest.mark.parametrize(
    "robots,allowed",
    [
        ("", True),
        ("User-agent: OtherBot\nDisallow: /", True),
        ("User-agent: *\nDisallow: /contact-form-private", True),
        ("User-agent: *\nDisallow: /", False),
        ("User-agent: *\nDisallow: /*", False),
        ("User-agent: NeocortexScoutBot\nDisallow: /contact", False),
    ],
)
def test_robots_allow(robots, allowed):
    assert robots_allow(robots, "NeocortexScoutBot", "/contact") is allowed
