"""Port of `gbp-claim.test.ts`
(`scout-legacy/apps/api/src/providers/discovery/`).

Only `parseGbpClaimHtml`/`inferClaimFromPlacesSignals` are covered by the
TS test file — `scrapeGbpClaimStatus` has no TS unit test either (it needs
a real/mocked `fetch`). SSRF coverage below is Python-only.
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.scout import gbp_claim
from neocortex.scout.gbp_claim import (
    infer_claim_from_places_signals,
    maps_place_url,
    parse_gbp_claim_html,
    scrape_gbp_claim_status,
)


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


def test_maps_place_url_rejects_non_google_maps_uri():
    constructed = maps_place_url("ChIJ_test")
    assert "place_id:ChIJ_test" in constructed
    assert maps_place_url("ChIJ_test", maps_uri="http://127.0.0.1/") == constructed
    assert maps_place_url("ChIJ_test", maps_uri="https://evil.com/maps") == constructed
    safe = "https://www.google.com/maps/place/?q=place_id:ChIJ_safe"
    assert maps_place_url("ChIJ_test", maps_uri=safe) == safe


@pytest.mark.asyncio
async def test_scrape_blocks_ssrf_maps_uri(
    monkeypatch: pytest.MonkeyPatch, fake_fetch_response
) -> None:
    calls: list[str] = []

    async def recording_fetch(url: str, **kwargs: Any) -> Any:
        calls.append(url)
        return fake_fetch_response(status=200, body="<html>Claim this business</html>")

    monkeypatch.setattr(gbp_claim, "fetch", recording_fetch)

    result = await scrape_gbp_claim_status("ChIJ_test", maps_uri="http://127.0.0.1/")

    assert all("127.0.0.1" not in url for url in calls)
    if not calls:
        assert result == {"status": "unknown", "snippet": "ssrf_blocked"}
    else:
        assert "google.com" in calls[0]
        assert result["status"] == "unclaimed"
