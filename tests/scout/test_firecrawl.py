"""Browser-rendered pages through Firecrawl, and their use in research."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

import neocortex.scout.firecrawl as firecrawl
import neocortex.scout.research as research_module
from neocortex.db.session import Database
from neocortex.db.repos.business_research import BusinessResearchRepo
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.scout.enrichment.types import ProviderRotateError
from neocortex.scout.firecrawl import fetch_with_firecrawl, is_js_shell, needs_browser
from neocortex.scout.free_tier import FreeTierExhausted
from neocortex.scout.ssrf import SsrfError
from neocortex.scout.website_fetcher import MAX_BYTES
from scout_fakes import FakeRawD1Binding

KEY = "fc-secret"
SHELL = (
    '<html><head><title>Acme</title><script src="/app.js"></script></head>'
    '<body><noscript>You need to enable JavaScript to run this app.</noscript>'
    '<div id="root"></div></body></html>'
)
RENDERED = (
    "<html><head><title>Acme Dental</title></head><body><header>"
    '<a href="/services">Services</a><a href="/contact-us#form">Contact</a></header>'
    "<h1>Family dentist</h1><p>Call us, or book online. We see new patients every day.</p>"
    '<footer><a href="mailto:hi@acme-dental.com">Mail</a></footer></body></html>'
)
CONTACT = "<html><body><h1>Contact</h1><form></form><p>Write to us any time.</p></body></html>"
CLOUDFLARE = (
    "<html><head><title>Just a moment...</title></head><body><script>window._cf_chl_opt={}"
    "</script><noscript>Enable JavaScript and cookies to continue</noscript></body></html>"
)


class _Res:
    def __init__(self, data, status=200):
        self.status = status
        self._data = data

    async def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data

    async def text(self):
        return json.dumps(self._data)


class _Fetch:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    def targets(self):
        return [json.loads(kwargs["body"])["url"] for _, kwargs in self.calls]


def _scrape(raw=RENDERED, html="", status=200, url="https://acme.test/", **meta):
    return _Res(
        {
            "success": True,
            "data": {
                "rawHtml": raw,
                "html": html,
                "metadata": {
                    "statusCode": status,
                    "url": url,
                    "contentType": "text/html; charset=utf-8",
                    **meta,
                },
            },
        }
    )


def _env(**attrs):
    return SimpleNamespace(DB=FakeRawD1Binding(), FIRECRAWL_API_KEY=KEY, **attrs)


def _use(monkeypatch, *responses):
    fetch = _Fetch(*responses)
    monkeypatch.setattr(firecrawl, "fetch", fetch)
    return fetch


async def _booked(env):
    row = env.DB._conn.execute(
        "SELECT COALESCE(SUM(credits_used), 0) AS n FROM provider_usage "
        "WHERE provider = 'firecrawl' AND operation = 'free_tier'"
    ).fetchone()
    return row["n"]


def _fetched(html="", status=200, error="", robots_txt="", others=()):
    home = {
        "url": "https://acme.test/",
        "path": "/",
        "status": status,
        "final_url": "https://acme.test/",
        "content_type": "text/html",
        "html": html,
        "error": error,
    }
    return {
        "origin": "https://acme.test",
        "ssl_enabled": True,
        "pages": [home, *others],
        "robots_txt": robots_txt,
    }


# --- needs_browser -----------------------------------------------------------


@pytest.mark.parametrize(
    "fetched",
    [
        _fetched(status=0, error="TLS handshake failed"),
        _fetched(status=500),
        _fetched(status=503),
        _fetched(html="  \n"),
        _fetched(html=SHELL),
        _fetched(html="<body><app-root></app-root><script src=main.js></script></body>"),
        _fetched(html="<body><div class=x>Loading...</div><script>go()</script></body>"),
        _fetched(html=SHELL, robots_txt="User-agent: *\nDisallow: /admin"),
        _fetched(html=SHELL, robots_txt="User-agent: *\nDisallow:"),
        _fetched(html=SHELL, robots_txt="User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nAllow: /"),
        # A form widget's script is not a bot challenge.
        _fetched(
            html=SHELL.replace(
                "</head>", '<script src="https://www.google.com/recaptcha/api.js"></script></head>'
            )
        ),
    ],
)
def test_unreadable_homepages_need_a_browser(fetched):
    assert needs_browser(fetched) is True


@pytest.mark.parametrize("status", [202, 301, 400, 401, 403, 404, 407, 410, 429, 451])
def test_refused_or_missing_homepages_do_not(status):
    assert needs_browser(_fetched(status=status)) is False


@pytest.mark.parametrize(
    "error",
    [
        "Blocked private/metadata IP: 10.0.0.1",
        "Blocked hostname: localhost",
        "Only http/https URLs are allowed",
        "Missing hostname",
        "Too many redirects",
    ],
)
def test_ssrf_rejections_and_redirect_loops_do_not(error):
    assert needs_browser(_fetched(status=0, error=error)) is False


@pytest.mark.parametrize(
    "html",
    [
        CLOUDFLARE,
        "<body><script src='https://ct.captcha-delivery.com/c.js'></script></body>",
        "<body><script>x()</script>Checking your browser</body>",
    ],
)
def test_bot_challenges_do_not(html):
    assert needs_browser(_fetched(html=html)) is False


@pytest.mark.parametrize(
    "robots",
    [
        "User-agent: *\nDisallow: /",
        "User-agent: *\nDisallow: /*",
        "User-agent: NeocortexScoutBot\nDisallow: /\n\nUser-agent: *\nAllow: /",
        "User-agent: GPTBot\nUser-agent: FirecrawlAgent\nDisallow: /",
    ],
)
def test_robots_disallow_wins(robots):
    assert needs_browser(_fetched(html=SHELL, robots_txt=robots)) is False


@pytest.mark.parametrize(
    "html",
    [
        RENDERED,
        # Short static pages, with an analytics script.
        '<body><h1>Acme</h1><a href="tel:5551234">555-1234</a><script src="ga.js"></script></body>',
        '<body><img src="soon.png"><script src="ga.js"></script></body>',
        "<body>Coming soon</body>",
    ],
)
def test_static_pages_are_not_shells(html):
    assert is_js_shell(html) is False
    assert needs_browser(_fetched(html=html)) is False


def test_other_non_pages_do_not_need_a_browser():
    unsupported = "Unsupported content-type: application/pdf"
    assert needs_browser(_fetched(error=unsupported)) is False
    assert needs_browser(_fetched(status=500, error=unsupported)) is False
    assert needs_browser({"pages": []}) is False
    assert needs_browser({}) is False


@pytest.mark.parametrize("unit", ["<script>", "<!--", "<", "<a ", "<div id=root ", "<title>"])
def test_hostile_html_is_handled_in_linear_time(unit):
    html = "<script></script>" + unit * (MAX_BYTES // len(unit))
    started = time.monotonic()
    needs_browser(_fetched(html=html))
    firecrawl._contact_link(html, "https://acme.test/")
    assert time.monotonic() - started < 5


# --- fetch_with_firecrawl ----------------------------------------------------


@pytest.mark.asyncio
async def test_scrapes_homepage_and_linked_contact_page(monkeypatch):
    env = _env()
    fetch = _use(
        monkeypatch, _scrape(), _scrape(CONTACT, url="https://acme.test/contact-us")
    )
    pages = await fetch_with_firecrawl(env, "https://acme.test/landing?x=1")

    url, call = fetch.calls[0]
    assert url == "https://api.firecrawl.dev/v2/scrape"
    assert call["method"] == "POST"
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    assert json.loads(call["body"]) == {
        "url": "https://acme.test/",
        "formats": ["rawHtml", "html"],
        "onlyMainContent": False,
        "proxy": "basic",
        "webBotAuth": True,
        "skipTlsVerification": False,
        "parsers": [],
        "timeout": 30_000,
    }
    assert fetch.targets() == ["https://acme.test/", "https://acme.test/contact-us"]
    assert pages[0] == {
        "url": "https://acme.test/",
        "path": "/",
        "status": 200,
        "final_url": "https://acme.test/",
        "content_type": "text/html; charset=utf-8",
        "html": RENDERED,
        "error": "",
        "source": "firecrawl",
    }
    assert (pages[1]["path"], pages[1]["html"]) == ("/contact-us", CONTACT)
    assert await _booked(env) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "href",
    [
        "https://other.test/contact",
        "/blog/contact-lenses",
        "#contact",
        "mailto:contact@acme.test",
        "http://[bad/contact",
    ],
)
async def test_only_a_same_site_contact_page_is_followed(monkeypatch, href):
    fetch = _use(monkeypatch, _scrape(RENDERED.replace("/contact-us#form", href)))
    assert len(await fetch_with_firecrawl(_env(), "https://acme.test")) == 1
    assert len(fetch.calls) == 1


@pytest.mark.asyncio
async def test_raw_shell_is_read_with_the_rendered_body(monkeypatch):
    body = "<body><h1>Family dentist</h1><p>Open today</p></body>"
    _use(monkeypatch, _scrape(SHELL, html=body))
    [page] = await fetch_with_firecrawl(_env(), "https://acme.test")
    assert "Family dentist" in page["html"]
    assert "<title>Acme</title>" in page["html"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        *[_scrape(status=status) for status in (401, 403, 404, 429, 500)],
        _scrape(status=None),
        _scrape(CLOUDFLARE),
        _scrape(SHELL),
        _scrape(contentType="application/pdf"),
        _scrape(url="http://169.254.169.254/"),
        _scrape(raw=None, html=None),
        _scrape(raw=5, html=["x"], url=7, contentType={}),
        _Res({"success": True, "data": {"rawHtml": RENDERED, "metadata": None}}),
    ],
)
async def test_refused_or_malformed_scrapes_give_no_html(monkeypatch, response):
    fetch = _use(monkeypatch, response)
    [page] = await fetch_with_firecrawl(_env(), "https://acme.test")
    assert page["html"] == ""
    assert page["error"]
    assert None not in page.values()
    assert len(fetch.calls) == 1


@pytest.mark.asyncio
async def test_html_is_capped(monkeypatch):
    _use(monkeypatch, _scrape("<h1>é</h1>" + "é" * MAX_BYTES))
    [page] = await fetch_with_firecrawl(_env(), "https://acme.test")
    assert MAX_BYTES - 2 < len(page["html"].encode()) <= MAX_BYTES


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 402, 408, 429, 500])
async def test_http_errors_rotate_without_leaking_the_key(monkeypatch, status):
    _use(monkeypatch, _Res({"error": f"bad key {KEY}"}, status))
    with pytest.raises(ProviderRotateError) as err:
        await fetch_with_firecrawl(_env(), "https://acme.test")
    assert err.value.status == status
    assert "bad key" in str(err.value)
    assert KEY not in str(err.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body", [None, [], {}, {"success": False, "data": {}}, {"data": "x"}, ValueError("not json")]
)
async def test_malformed_bodies_rotate(monkeypatch, body):
    _use(monkeypatch, _Res(body))
    with pytest.raises(ProviderRotateError):
        await fetch_with_firecrawl(_env(), "https://acme.test")


@pytest.mark.asyncio
async def test_no_request_past_the_cap(monkeypatch):
    fetch = _use(monkeypatch)
    with pytest.raises(FreeTierExhausted):
        await fetch_with_firecrawl(_env(FIRECRAWL_CAP="0"), "https://acme.test")
    assert fetch.calls == []


@pytest.mark.asyncio
async def test_homepage_survives_a_failed_contact_page(monkeypatch):
    env = _env(FIRECRAWL_CAP="1")
    fetch = _use(monkeypatch, _scrape())
    [page] = await fetch_with_firecrawl(env, "https://acme.test")
    assert page["html"] == RENDERED
    assert len(fetch.calls) == 1


@pytest.mark.asyncio
async def test_unsafe_social_and_unconfigured_send_nothing(monkeypatch):
    env = _env()
    fetch = _use(monkeypatch)
    with pytest.raises(SsrfError):
        await fetch_with_firecrawl(env, "http://127.0.0.1/")
    assert await fetch_with_firecrawl(env, "https://www.instagram.com/acme") == []
    assert await fetch_with_firecrawl(SimpleNamespace(DB=env.DB), "https://acme.test") == []
    assert fetch.calls == []
    assert await _booked(env) == 0


# --- research ----------------------------------------------------------------


@pytest.fixture
def research(monkeypatch):
    """Run research on a site our own fetcher reads as `fetched`."""

    async def _noop(env, business_id, force=False, start_brief=True):
        return {"ok": True}

    monkeypatch.setattr("neocortex.scout.analysis.run_business_analysis", _noop)
    monkeypatch.setattr("neocortex.scout.enrichment_service.run_business_enrichment", _noop)

    async def _run(env, fetched):
        async def _fetch_website(_url):
            return fetched

        monkeypatch.setattr(research_module, "fetch_website", _fetch_website)
        db = Database(env.DB)
        business = await BusinessesRepo(db).create(name="Acme", website_url="https://acme.test")
        result = await research_module.run_business_research(env, business["id"])
        return result, await BusinessResearchRepo(db).get_by_business_id(business["id"])

    return _run


@pytest.mark.asyncio
async def test_research_uses_the_rendered_pages(monkeypatch, research):
    _use(monkeypatch, _scrape(), _scrape(CONTACT, url="https://acme.test/contact-us"))
    about = {"path": "/about", "status": 200, "html": SHELL}
    result, row = await research(_env(), _fetched(html=SHELL, others=[about]))

    assert result["ok"] is True
    assert row["website_status"] == "ok"
    assert row["website_title"] == "Acme Dental"
    assert row["has_contact_form"] == 1
    assert row["ssl_enabled"] == 1
    assert "hi@acme-dental.com" in row["signals_json"]
    pages = json.loads(row["pages_json"])
    assert [(p["path"], p["source"]) for p in pages] == [
        ("/", "firecrawl"),
        ("/contact-us", "firecrawl"),
    ]


@pytest.mark.asyncio
async def test_research_keeps_pages_we_could_read_ourselves(monkeypatch, research):
    _use(monkeypatch, _scrape("<h1>Acme</h1><p>Dentist</p>"))
    contact = {"path": "/contact", "status": 200, "html": CONTACT}
    _, row = await research(_env(), _fetched(status=500, others=[contact]))
    pages = json.loads(row["pages_json"])
    assert [(p["path"], p["source"]) for p in pages] == [("/", "firecrawl"), ("/contact", "direct")]
    assert row["has_contact_form"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "attrs,responses",
    [
        ({}, [_Res({"error": "down"}, 500)]),
        ({}, [_scrape(status=403)]),
        ({}, []),  # the request itself raises
        ({"FIRECRAWL_CAP": "0"}, []),
    ],
)
async def test_research_falls_back_to_our_own_pages(monkeypatch, research, attrs, responses):
    _use(monkeypatch, *responses)
    result, row = await research(_env(**attrs), _fetched(html=SHELL))
    assert result["ok"] is True
    assert row["website_title"] == "Acme"
    assert json.loads(row["pages_json"])[0]["source"] == "direct"


@pytest.mark.asyncio
async def test_research_still_fails_when_nobody_can_read_the_site(monkeypatch, research):
    _use(monkeypatch, _Res({"error": "down"}, 500))
    result, row = await research(_env(), _fetched(status=0, error="DNS lookup failed"))
    assert result["ok"] is False
    assert row["research_summary"] == "Website returned no readable page (DNS lookup failed)"


@pytest.mark.asyncio
@pytest.mark.parametrize("fetched", [_fetched(html=RENDERED), _fetched(status=403)])
async def test_research_does_not_scrape_readable_or_refusing_sites(monkeypatch, research, fetched):
    fetch = _use(monkeypatch)
    await research(_env(), fetched)
    assert fetch.calls == []


@pytest.mark.asyncio
async def test_research_does_not_scrape_without_a_key(monkeypatch, research):
    fetch = _use(monkeypatch)
    result, _ = await research(SimpleNamespace(DB=FakeRawD1Binding()), _fetched(html=SHELL))
    assert result["ok"] is True
    assert fetch.calls == []
