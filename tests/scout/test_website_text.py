"""Tests for visible website text extraction."""

from __future__ import annotations

from neocortex.scout.website_text import extract_page_text, page_fact_id


def test_extract_page_text_drops_chrome_and_secrets():
    pages = [
        {
            "path": "/",
            "html": """
            <html><body>
            <nav>Home About Contact</nav>
            <script>var x = 1;</script>
            <div class="cookie-banner">We use cookies. Accept</div>
            <h1>Oak Street Plumbing</h1>
            <p>Family shop since 2004. Email hidden@oakstreet.test or call 512-555-0199.</p>
            <p>We offer financing on replacements.</p>
            </body></html>
            """,
        },
        {
            "path": "/about",
            "html": """
            <html><body>
            <nav>Home About Contact</nav>
            <h1>About Oak Street</h1>
            <p>Locally owned and owner-run.</p>
            <p>Family shop since 2004. Email hidden@oakstreet.test or call 512-555-0199.</p>
            </body></html>
            """,
        },
    ]
    text = extract_page_text(pages)
    assert "/" in text
    assert "/about" in text
    home = text["/"]
    assert "Oak Street Plumbing" in home
    assert "financing" in home.lower()
    assert "Home About Contact" not in home
    assert "cookies" not in home.lower()
    assert "hidden@oakstreet.test" not in home
    assert "512-555-0199" not in home
    assert "Family shop since 2004" not in text["/about"]
    assert "owner-run" in text["/about"].lower()
    assert page_fact_id("/") == "page.home"
    assert page_fact_id("/about") == "page.about"


def test_extract_page_text_unescapes_entities_and_caps_length():
    long_body = "Visible sentence about the shop. " * 200
    pages = [
        {
            "path": "/",
            "html": f"<html><body><p>Heat &amp; Air</p><p>{long_body}</p></body></html>",
        }
    ]
    text = extract_page_text(pages)
    assert "Heat & Air" in text["/"]
    assert "&amp;" not in text["/"]
    assert len(text["/"]) <= 1500
    assert sum(len(v) for v in text.values()) <= 5000


def test_extract_page_text_keeps_home_and_about_first():
    pages = [
        {"path": "/services", "html": "<html><body><p>Drain cleaning and water heaters.</p></body></html>"},
        {"path": "/about", "html": "<html><body><p>The owner still answers the phone.</p></body></html>"},
        {"path": "/", "html": "<html><body><p>Welcome to Mill Road Plumbing.</p></body></html>"},
    ]
    text = extract_page_text(pages)
    assert list(text)[0] == "/"
    assert "/about" in text


def test_hostile_pages_are_read_quickly_and_within_the_limit():
    import time

    pages = [
        "<div " * 100_000,
        "<div cookie " * 40_000,
        "<nav>" * 100_000 + "text",
        "<p>Short unique line number %d.</p>" * 14_000,
        "<!--" * 100_000,
        "1 (" * 160_000,
    ]
    started = time.perf_counter()
    text = extract_page_text([{"path": f"/{i}", "html": html[:500_000]} for i, html in enumerate(pages)])
    assert time.perf_counter() - started < 5
    assert sum(len(value) for value in text.values()) <= 5000


def test_unclosed_header_does_not_hide_the_page():
    text = extract_page_text([{"path": "/", "html": "<header><p>We groom dogs in Leeds since 1998."}])
    assert "since 1998" in text["/"]


def test_lines_shared_by_pages_are_dropped():
    shared = "<p>Call our friendly team today</p>"
    text = extract_page_text(
        [
            {"path": "/", "html": f"{shared}<p>Weddings by the lake</p>"},
            {"path": "/about", "html": f"{shared}<p>Run by two sisters</p>"},
        ]
    )
    assert text == {"/": "Weddings by the lake", "/about": "Run by two sisters"}
