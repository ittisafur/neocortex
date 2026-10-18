"""Google Places (New) discovery provider + deterministic mock fallback for
Scout lead discovery.

Ported from
`scout-legacy/apps/api/src/providers/discovery/google-places-provider.ts`
and `.../mock-discovery-provider.ts` — logic only, not syntax. Uses
`workers.fetch` for the two Google Places API (New) calls (this Pyodide
Worker runtime can't use `httpx`/any socket-based client).

Deviation from the TS source: `DiscoveredBusiness`'s numeric fields
(`latitude`, `longitude`, `rating`, `reviewCount`, `photoCount`) are
`number | null` there; every dict returned here uses `0` (not `None`/`""`)
for those when absent — this repo's never-null convention uses the zero
value of a field's actual type for numeric D1 columns, not a universal
empty-string sentinel. String fields (`address`, `phone`, `website_url`,
`domain`, `business_status`, `google_maps_uri`, ...) default to `""`, and
`types` defaults to `[]`, matching the rest of the Scout port.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

from workers import fetch

from neocortex.scout.normalize import normalize_domain

TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
PLACE_DETAILS_URL = "https://places.googleapis.com/v1/places"

SEARCH_FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.location",
        "places.types",
        "places.nationalPhoneNumber",
        "places.websiteUri",
        "places.addressComponents",
        "places.businessStatus",
        "places.googleMapsUri",
        "places.rating",
        "places.userRatingCount",
        "places.photos",
    ]
)

DETAILS_FIELD_MASK = ",".join(
    [
        "id",
        "displayName",
        "formattedAddress",
        "location",
        "types",
        "nationalPhoneNumber",
        "websiteUri",
        "addressComponents",
        "businessStatus",
        "googleMapsUri",
        "rating",
        "userRatingCount",
        "photos",
    ]
)


def _component(place: dict, type_: str, prefer_short: bool = False) -> str:
    for candidate in place.get("addressComponents") or []:
        if type_ in (candidate.get("types") or []):
            if prefer_short:
                return candidate.get("shortText") or candidate.get("longText") or ""
            return candidate.get("longText") or candidate.get("shortText") or ""
    return ""


def map_place(place: dict, industry_fallback: str) -> dict:
    """Port of `mapPlace`. Returns `{}` (falsy) if `place` is missing
    `id`/`displayName.text`, mirroring the TS `null` return."""
    display_name = place.get("displayName") or {}
    name = display_name.get("text") or ""
    if not place.get("id") or not name:
        return {}

    website_url = place.get("websiteUri") or ""
    location = place.get("location") or {}
    return {
        "provider": "google_places",
        "provider_record_id": place["id"],
        "name": name,
        "address": place.get("formattedAddress") or "",
        "city": _component(place, "locality") or _component(place, "postal_town"),
        "state": _component(place, "administrative_area_level_1", prefer_short=True),
        "country": _component(place, "country", prefer_short=True),
        "postal_code": _component(place, "postal_code"),
        "latitude": location.get("latitude") or 0,
        "longitude": location.get("longitude") or 0,
        "phone": place.get("nationalPhoneNumber") or "",
        "website_url": website_url,
        "domain": normalize_domain(website_url),
        "industry": industry_fallback,
        "types": place.get("types") or [],
        "business_status": place.get("businessStatus") or "",
        "google_maps_uri": place.get("googleMapsUri") or "",
        "rating": place.get("rating") or 0,
        "review_count": place.get("userRatingCount") or 0,
        "photo_count": len(place.get("photos") or []),
        "raw_reference": place["id"],
    }


def _build_text_query(industry: str, geography: dict) -> str:
    cities = geography.get("cities") or []
    states = geography.get("states") or []
    country = geography.get("country") or ""
    parts = [industry]
    if cities:
        parts.append(" ".join(cities))
    if states:
        parts.append(" ".join(states))
    parts.append(country)
    return " ".join(p for p in parts if p)


class GooglePlacesProvider:
    """Port of `GooglePlacesProvider`."""

    name = "google_places"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    async def search_businesses(
        self,
        *,
        industry: str,
        geography: dict,
        max_results: int,
        on_progress: Callable[[dict], Awaitable[None]] | None = None,
    ) -> list[dict]:
        """Port of `searchBusinesses`. `geography` is
        `{"country": str, "states": [str], "cities": [str]}`."""
        if not self.api_key:
            raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")

        results: list[dict] = []
        cities = geography.get("cities") or [""]

        for city in cities:
            if len(results) >= max_results:
                break

            city_geography = dict(geography)
            city_geography["cities"] = [city] if city else (geography.get("cities") or [])

            if on_progress:
                detail = (
                    f"Searching Google Places · {city}" if city else "Searching Google Places"
                )
                await on_progress(
                    {
                        "stage": "searching_places",
                        "provider": "google_places",
                        "detail": detail,
                    }
                )

            page_size = min(20, max_results - len(results))
            body: dict[str, Any] = {
                "textQuery": _build_text_query(industry, city_geography),
                "pageSize": page_size,
                "languageCode": "en",
            }

            response = await fetch(
                TEXT_SEARCH_URL,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": self.api_key,
                    "X-Goog-FieldMask": SEARCH_FIELD_MASK,
                },
                body=json.dumps(body),
            )

            if not (200 <= response.status < 300):
                text = await response.text()
                raise RuntimeError(f"Google Places search failed ({response.status}): {text}")

            data = await response.json()
            for place in data.get("places") or []:
                mapped = map_place(place, industry)
                if mapped:
                    results.append(mapped)
                if len(results) >= max_results:
                    break

        return results[:max_results]

    async def get_business_details(self, provider_record_id: str) -> dict:
        """Port of `getBusinessDetails`. Returns `{}` on a 404 (mirroring
        the TS `null` return)."""
        if not self.api_key:
            raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")

        response = await fetch(
            f"{PLACE_DETAILS_URL}/{quote(provider_record_id, safe='')}",
            method="GET",
            headers={
                "X-Goog-Api-Key": self.api_key,
                "X-Goog-FieldMask": DETAILS_FIELD_MASK,
            },
        )

        if response.status == 404:
            return {}
        if not (200 <= response.status < 300):
            text = await response.text()
            raise RuntimeError(f"Google Places details failed ({response.status}): {text}")

        place = await response.json()
        return map_place(place, "")


class MockDiscoveryProvider:
    """Deterministic local provider used when `GOOGLE_MAPS_API_KEY` isn't
    set. Lets discovery still work end-to-end, in a degraded way, without
    burning Google Places credits. Port of `MockDiscoveryProvider`
    (`mock-discovery-provider.ts`) — no network calls."""

    name = "google_places"

    async def search_businesses(
        self,
        *,
        industry: str,
        geography: dict,
        max_results: int,
        on_progress: Callable[[dict], Awaitable[None]] | None = None,
    ) -> list[dict]:
        cities = geography.get("cities") or []
        states = geography.get("states") or []
        city = cities[0] if cities else "Austin"
        state = states[0] if states else "TX"
        country = geography.get("country") or ""
        count = min(max_results, 5)

        if on_progress:
            await on_progress(
                {
                    "stage": "searching_places",
                    "provider": "google_places",
                    "detail": f"Searching Google Places · {city}",
                }
            )

        items: list[dict] = []
        for i in range(1, count + 1):
            slug = f"{re.sub(r'\\s+', '', industry.lower())}-{city.lower()}-{i}"
            items.append(
                {
                    "provider": "google_places",
                    "provider_record_id": f"mock_places_{slug}",
                    "name": f"{city} {industry} Co {i}",
                    "address": f"{100 + i} Main St, {city}, {state}",
                    "city": city,
                    "state": state,
                    "country": country,
                    "postal_code": "78701",
                    "latitude": 30.26 + i * 0.01,
                    "longitude": -97.74 - i * 0.01,
                    "phone": f"51255501{i:02d}",
                    "website_url": f"https://www.{slug}.example" if i % 2 == 0 else "",
                    "domain": f"{slug}.example" if i % 2 == 0 else "",
                    "industry": industry,
                    "types": ["mock_business"],
                    "business_status": "OPERATIONAL",
                    "google_maps_uri": "",
                    "rating": 4.2,
                    "review_count": 12,
                    "photo_count": 3,
                    "raw_reference": f"mock_places_{slug}",
                }
            )
        return items

    async def get_business_details(self, provider_record_id: str) -> dict:
        if not provider_record_id.startswith("mock_places_"):
            return {}
        return {
            "provider": "google_places",
            "provider_record_id": provider_record_id,
            "name": "Mock Business",
            "address": "",
            "city": "",
            "state": "",
            "country": "US",
            "postal_code": "",
            "latitude": 0,
            "longitude": 0,
            "phone": "",
            "website_url": "",
            "domain": "",
            "industry": "",
            "types": ["mock_business"],
        }
