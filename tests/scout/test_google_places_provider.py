"""Port of `google-places-provider.test.ts`
(`scout-legacy/apps/api/src/providers/discovery/`).

The TS test injects a `fetchMock` via `GooglePlacesProvider`'s constructor
second argument. This port's `GooglePlacesProvider.__init__` only takes
`api_key` (per the fixed contract this module was built against), so the
equivalent here monkeypatches the module-level `fetch` name that
`google_places.py` imported via `from workers import fetch` — see
`tests/scout/conftest.py`'s docstring for why that works regardless of how
`fetch` originally got bound.
"""

from __future__ import annotations

from typing import Any

import pytest

from neocortex.scout.providers import google_places
from neocortex.scout.providers.google_places import GooglePlacesProvider


class _RecordingFetch:
    """Records every call it receives and always returns the same
    pre-built fake response — enough to assert on both the mapped result
    and the exact request shape (headers/field mask), same as the TS
    `vi.fn()` mock."""

    def __init__(self, response: Any) -> None:
        self._response = response
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, url: str, **kwargs: Any) -> Any:
        self.calls.append((url, kwargs))
        return self._response


@pytest.mark.asyncio
async def test_maps_text_search_results_with_explicit_field_usage(
    monkeypatch: pytest.MonkeyPatch, fake_fetch_response
) -> None:
    place = {
        "id": "places/123",
        "displayName": {"text": "Austin HVAC Pros"},
        "formattedAddress": "1 Congress Ave, Austin, TX 78701",
        "location": {"latitude": 30.26, "longitude": -97.74},
        "types": ["hvac_contractor"],
        "nationalPhoneNumber": "(512) 555-0100",
        "websiteUri": "https://www.austinhvac.com",
        "addressComponents": [
            {"longText": "Austin", "shortText": "Austin", "types": ["locality"]},
            {
                "longText": "Texas",
                "shortText": "TX",
                "types": ["administrative_area_level_1"],
            },
            {"longText": "United States", "shortText": "US", "types": ["country"]},
            {"longText": "78701", "shortText": "78701", "types": ["postal_code"]},
        ],
    }
    response = fake_fetch_response(status=200, json_data={"places": [place]})
    recording_fetch = _RecordingFetch(response)
    monkeypatch.setattr(google_places, "fetch", recording_fetch)

    provider = GooglePlacesProvider("test-key")
    results = await provider.search_businesses(
        industry="HVAC",
        geography={"country": "US", "states": ["TX"], "cities": ["Austin"]},
        max_results=10,
    )

    assert len(results) == 1
    assert results[0]["name"] == "Austin HVAC Pros"
    assert results[0]["domain"] == "austinhvac.com"
    assert results[0]["state"] == "TX"
    assert len(recording_fetch.calls) == 1

    _url, kwargs = recording_fetch.calls[0]
    headers = kwargs["headers"]
    assert "places.id" in headers["X-Goog-FieldMask"]
    assert "places.businessStatus" in headers["X-Goog-FieldMask"]
    assert "places.googleMapsUri" in headers["X-Goog-FieldMask"]
    assert "*" not in headers["X-Goog-FieldMask"]


@pytest.mark.asyncio
async def test_high_review_counts_are_kept(
    monkeypatch: pytest.MonkeyPatch, fake_fetch_response
) -> None:
    place = {
        "id": "places/big",
        "displayName": {"text": "Big HVAC"},
        "formattedAddress": "1 Congress Ave, Austin, TX 78701",
        "location": {"latitude": 30.26, "longitude": -97.74},
        "types": ["hvac_contractor"],
        "nationalPhoneNumber": "(512) 555-0100",
        "websiteUri": "https://www.bighvac.com",
        "userRatingCount": 2400,
        "addressComponents": [
            {"longText": "Austin", "shortText": "Austin", "types": ["locality"]},
            {
                "longText": "Texas",
                "shortText": "TX",
                "types": ["administrative_area_level_1"],
            },
            {"longText": "United States", "shortText": "US", "types": ["country"]},
            {"longText": "78701", "shortText": "78701", "types": ["postal_code"]},
        ],
    }
    response = fake_fetch_response(status=200, json_data={"places": [place]})
    monkeypatch.setattr(google_places, "fetch", _RecordingFetch(response))
    provider = GooglePlacesProvider("test-key")
    results = await provider.search_businesses(
        industry="HVAC",
        geography={"country": "US", "states": ["TX"], "cities": ["Austin"]},
        max_results=10,
    )
    assert len(results) == 1
    assert results[0]["review_count"] == 2400
