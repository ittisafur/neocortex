"""Port of `website-signals.test.ts`
(`scout-legacy/apps/api/src/services/`) — both the `extractSignals` and
the `computeDeterministicScores`/`shouldAnalyzeWithAi` describe blocks live
in that one TS file, kept together here too."""

from __future__ import annotations

from neocortex.scout.deterministic_scores import (
    compute_deterministic_scores,
    should_analyze_with_ai,
)
from neocortex.scout.website_signals import extract_signals


def test_detects_form_booking_phone_and_analytics():
    html = """
      <html><head>
        <title>ABC Plumbing</title>
        <meta name="viewport" content="width=device-width" />
        <meta name="description" content="Local plumber" />
        <script src="https://www.googletagmanager.com/gtag/js"></script>
      </head><body>
        <h1>Welcome</h1>
        <a href="tel:+15125550100">Call now</a>
        <a href="https://calendly.com/abc">Book online</a>
        <form action="/contact"><input name="email" /></form>
      </body></html>
    """
    signals = extract_signals(
        [
            {
                "url": "https://example.com/",
                "path": "/",
                "status": 200,
                "final_url": "https://example.com/",
                "content_type": "text/html",
                "html": html,
            }
        ]
    )
    assert signals["website_title"] == "ABC Plumbing"
    assert signals["has_contact_form"] is True
    assert signals["has_booking"] is True
    assert signals["has_phone_cta"] is True
    assert signals["has_analytics"] is True
    assert signals["has_viewport_meta"] is True
    assert len(signals["evidence"]) > 0


def test_scores_phone_only_sites_as_opportunity_prone():
    signals = extract_signals(
        [
            {
                "url": "https://example.com/",
                "path": "/",
                "status": 200,
                "final_url": "https://example.com/",
                "content_type": "text/html",
                "html": (
                    "<html><head><title>X</title></head>"
                    '<body><a href="tel:1">Call</a></body></html>'
                ),
            }
        ]
    )
    scores = compute_deterministic_scores(signals, True)
    assert scores["lead_capture_score"] < 80
    assert should_analyze_with_ai(scores) is True


def _page(html: str, path: str = "/contact") -> dict:
    return {"url": f"https://example.org{path}", "path": path, "html": html}


def test_contact_hits_capture_mailto_visible_and_obfuscated_emails():
    html = """
      <a href="mailto:Owner@Smithplumbing.com?subject=Hi">Email us</a>
      <p>Billing: accounts [at] smithplumbing [dot] com</p>
      <a href="tel:+1 (512) 555-0100">Call</a>
      <img src="logo@2x.png"> <span>error@sentry.io</span>
      <script>var x = "hidden@smithplumbing.com";</script>
    """
    hits = extract_signals([_page(html)])["contact_hits"]
    emails = {h["value"] for h in hits if h["kind"] == "email"}
    phones = {h["value"] for h in hits if h["kind"] == "phone"}
    assert emails == {"owner@smithplumbing.com", "accounts@smithplumbing.com"}
    assert phones == {"+15125550100"}
    assert all(h["source_path"] == "/contact" for h in hits)


def test_contact_hits_dedupe_across_pages():
    html = '<a href="mailto:info@abc.com">info@abc.com</a>'
    hits = extract_signals([_page(html, "/"), _page(html, "/about")])["contact_hits"]
    assert [h["value"] for h in hits] == ["info@abc.com"]


def test_bare_appointment_is_not_booking():
    signals = extract_signals([_page("<p>Call to make an appointment</p>")])
    assert signals["has_booking"] is False


def test_booking_vendors_match_raw_html_including_scripts():
    html = '<script src="https://scheduler.servicetitan.com/widget.js"></script>'
    assert extract_signals([_page(html)])["has_booking"] is True
    html = '<script src="https://clienthub.getjobber.com/booking"></script>'
    assert extract_signals([_page(html)])["has_booking"] is True
    html = '<script src="https://scheduler.netic.ai/widget.js"></script>'
    assert extract_signals([_page(html)])["has_booking"] is True
    html = "<script>window.NeticScheduler = {};</script>"
    assert extract_signals([_page(html)])["has_booking"] is True


def test_booking_phrases_and_book_links_in_stripped_html():
    assert extract_signals([_page('<a href="/book-now">Go</a>')])["has_booking"] is True
    assert extract_signals([_page("<p>Book_Online today</p>")])["has_booking"] is False
    assert extract_signals([_page("<p>Schedule online</p><form></form>")])["has_booking"] is False
    assert extract_signals([_page('<a href="/contact">Schedule online</a><form></form>')])[
        "has_booking"
    ] is False
    assert extract_signals([_page('<a href="https://calendly.com/abc">Schedule online</a>')])[
        "has_booking"
    ] is True
    assert extract_signals([_page('<a href="/booking">Schedule</a>')])["has_booking"] is True
    # Script bodies are stripped, so a phrase that only appears there is ignored.
    html = "<script>var cta = 'book now';</script><p>Hello</p>"
    assert extract_signals([_page(html)])["has_booking"] is False


def test_chat_and_payment_extra_signals():
    html = '<script src="https://webchat.scheduleengine.net/x.js"></script>'
    assert extract_signals([_page(html)])["has_chat"] is True
    html = '<script src="https://connect.podium.com/widget.js"></script>'
    assert extract_signals([_page(html)])["has_chat"] is True
    assert extract_signals([_page("<p>Pay online or pay my bill</p>")])[
        "has_online_payment"
    ] is True
    html = "<script>pay your bill</script><p>Hello</p>"
    assert extract_signals([_page(html)])["has_online_payment"] is False


def test_booking_patterns_stay_fast_on_long_text():
    import time

    started = time.perf_counter()
    extract_signals([_page("<p>" + ("book" * 50_000) + "</p>")])
    extract_signals([_page('<a href="/' + ("a" * 50_000) + '">x</a>')])
    assert time.perf_counter() - started < 1
