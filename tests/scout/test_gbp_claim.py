"""Port of `gbp-claim.test.ts`
(`scout-legacy/apps/api/src/providers/discovery/`).

Only `parseGbpClaimHtml`/`inferClaimFromPlacesSignals` are covered by the
TS test file — `scrapeGbpClaimStatus` has no TS unit test either (it needs
a real/mocked `fetch`), so none is ported here.
"""

from __future__ import annotations

from neocortex.scout.gbp_claim import infer_claim_from_places_signals, parse_gbp_claim_html


def test_detects_unclaimed_listings():
    assert parse_gbp_claim_html("<div>Claim this business</div>")["status"] == "unclaimed"
    assert parse_gbp_claim_html("Own this business on Google")["status"] == "unclaimed"


def test_detects_claimed_or_managed_cues():
    assert parse_gbp_claim_html('{"isClaimed":true,"name":"Acme"}')["status"] == "claimed"
    assert parse_gbp_claim_html("<span>Verified business</span>")["status"] == "claimed"


def test_infers_claim_from_places_signals_when_scrape_is_blocked():
    heuristic = infer_claim_from_places_signals(
        review_count=12, photo_count=3, has_website=True, rating=4.5
    )
    assert heuristic["status"] == "claimed"

    # `{}` (falsy) is this port's equivalent of the TS `null` return.
    assert (
        infer_claim_from_places_signals(
            review_count=0, photo_count=0, has_website=False, rating=0
        )
        == {}
    )


def test_returns_unknown_when_no_cue():
    assert (
        parse_gbp_claim_html("<html><body>HVAC repair Austin</body></html>")["status"]
        == "unknown"
    )
