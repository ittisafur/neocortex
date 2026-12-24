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
import math
import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

from workers import fetch

from neocortex.scout.free_tier import FreeTierExhausted, spend
from neocortex.scout.geo import country_name
from neocortex.scout.normalize import normalize_domain
from neocortex.scout.pipeline_schemas import (
    GOOGLE_PLACE_ADAPTER,
    GOOGLE_SEARCH_ADAPTER,
    GooglePlacesSearchResponse,
)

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
        "nextPageToken",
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

# Google ranks the biggest firms first; above this a listing is a chain,
# not a local shop we can sell to.
_SMALL_REVIEW_MAX = 1000
_PAGE_SIZE = 20
_MAX_PAGES = 3


def _component(components: Any, type_: str, prefer_short: bool = False) -> str:
    for candidate in components or []:
        types = candidate.types if hasattr(candidate, "types") else candidate.get("types")
        if type_ in (types or []):
            short = (
                candidate.shortText
                if hasattr(candidate, "shortText")
                else candidate.get("shortText")
            )
            long = (
                candidate.longText
                if hasattr(candidate, "longText")
                else candidate.get("longText")
            )
            if prefer_short:
                return short or long or ""
            return long or short or ""
    return ""


def map_place(place: dict, industry_fallback: str) -> dict:
    """Port of `mapPlace`. Returns `{}` (falsy) if `place` is missing
    `id`/`displayName.text`, mirroring the TS `null` return."""
    if not isinstance(place, dict):
        place.get("displayName")
    parsed = GOOGLE_PLACE_ADAPTER.validate_python(place)
    display_name = parsed.displayName
    name = (display_name.text if display_name is not None else "") or ""
    if not parsed.id or not name:
        return {}

    website_url = parsed.websiteUri or ""
    location = parsed.location
    components = parsed.addressComponents
    return {
        "provider": "google_places",
        "provider_record_id": parsed.id,
        "name": name,
        "address": parsed.formattedAddress or "",
        "city": _component(components, "locality") or _component(components, "postal_town"),
        "state": _component(components, "administrative_area_level_1", prefer_short=True),
        "country": _component(components, "country", prefer_short=True),
        "postal_code": _component(components, "postal_code"),
        "latitude": location.latitude if location is not None else 0,
        "longitude": location.longitude if location is not None else 0,
        "phone": parsed.nationalPhoneNumber or "",
        "website_url": website_url,
        "domain": normalize_domain(website_url),
        "industry": industry_fallback,
        "types": parsed.types or [],
        "business_status": parsed.businessStatus or "",
        "google_maps_uri": parsed.googleMapsUri or "",
        "rating": parsed.rating or 0,
        "review_count": parsed.userRatingCount or 0,
        "photo_count": len(parsed.photos or []),
        "raw_reference": parsed.id,
    }


def _city_pairs(geography: dict) -> list[tuple[str, str]]:
    """`(city, state)` pairs for a campaign geography.

    Accepts both shapes: `cities` as plain names with an optional
    `city_states` mapping, or `cities` as `{city, state}` objects. A city
    with no known state falls back to the campaign's state only when exactly
    one state is selected; otherwise it is searched without a state rather
    than glued to every selected state."""
    states = [s for s in (geography.get("states") or []) if isinstance(s, str) and s]
    mapping = geography.get("city_states")
    if not isinstance(mapping, dict):
        mapping = {}
    fallback = states[0] if len(states) == 1 else ""
    pairs: list[tuple[str, str]] = []
    for item in geography.get("cities") or []:
        if isinstance(item, dict):
            city = str(item.get("city") or "").strip()
            state = str(item.get("state") or "").strip()
        else:
            city, state = str(item or "").strip(), ""
        if not city:
            continue
        state = state or str(mapping.get(city) or "").strip() or fallback
        pairs.append((city, state))
    return pairs


def _build_text_query(industry: str, geography: dict, city: str = "", state: str = "") -> str:
    """Places `textQuery`: industry + city + that city's own state + the
    country NAME ("BD" -> "Bangladesh"). Without a city, every selected
    state is included."""
    country = country_name(geography.get("country") or "")
    if city:
        parts = [industry, city, state, country]
    else:
        states = [s for s in (geography.get("states") or []) if isinstance(s, str)]
        parts = [industry, " ".join(states), country]
    return " ".join(p for p in parts if p)


class GooglePlacesProvider:
    """Port of `GooglePlacesProvider`."""

    name = "google_places"

    def __init__(self, api_key: str, env: Any = None) -> None:
        self.api_key = api_key
        self._env = env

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

        if max_results <= 0:
            return []

        pairs = (_city_pairs(geography) or [("", "")])[:max_results]
        share = math.ceil(max_results / len(pairs))
        by_city: list[list[dict]] = []
        seen: set[str] = set()

        for city, state in pairs:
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

            body: dict[str, Any] = {
                "textQuery": _build_text_query(industry, geography, city, state),
                # A page costs the same whatever its size.
                "pageSize": _PAGE_SIZE,
                "languageCode": "en",
            }
            city_rows: list[dict] = []
            small = 0

            # Another page only while this city is short of small shops.
            for _page in range(_MAX_PAGES):
                try:
                    if self._env is not None:
                        await spend(self._env, self.name)
                except FreeTierExhausted:
                    # Keep what this run already paid for.
                    if any(by_city) or city_rows:
                        if city_rows:
                            by_city.append(city_rows)
                        return _pick_businesses(by_city, max_results * 2)
                    raise
                data = await self._search_page(body)
                for place in data.places or []:
                    mapped = map_place(place, industry)
                    if not mapped:
                        continue
                    place_id = mapped["provider_record_id"]
                    if place_id in seen:
                        continue
                    if mapped.get("business_status") == "CLOSED_PERMANENTLY":
                        continue
                    seen.add(place_id)
                    city_rows.append(mapped)
                    if int(mapped.get("review_count") or 0) <= _SMALL_REVIEW_MAX:
                        small += 1
                next_token = data.nextPageToken or ""
                if not next_token or small >= share:
                    break
                body = {**body, "pageToken": next_token}

            by_city.append(city_rows)

        # Same pages as a run of `max_results`; extras are spares for blocked sites.
        return _pick_businesses(by_city, max_results * 2)

    async def _search_page(self, body: dict[str, Any]) -> GooglePlacesSearchResponse:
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
        if not isinstance(data, dict):
            data.get("places")
        return GOOGLE_SEARCH_ADAPTER.validate_python(data)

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


def _pick_businesses(by_city: list[list[dict]], max_results: int) -> list[dict]:
    """Round-robin small shops, then fill with the least-reviewed bigger ones."""
    picked: list[dict] = []
    taken: set[str] = set()
    indexes = [0] * len(by_city)
    progressed = True
    while len(picked) < max_results and progressed:
        progressed = False
        for i, rows in enumerate(by_city):
            while indexes[i] < len(rows):
                row = rows[indexes[i]]
                indexes[i] += 1
                place_id = row.get("provider_record_id") or ""
                if place_id in taken:
                    continue
                if int(row.get("review_count") or 0) > _SMALL_REVIEW_MAX:
                    continue
                taken.add(place_id)
                picked.append(row)
                progressed = True
                break
            if len(picked) >= max_results:
                return picked

    bigger = [
        row
        for rows in by_city
        for row in rows
        if (row.get("provider_record_id") or "") not in taken
        and int(row.get("review_count") or 0) > _SMALL_REVIEW_MAX
    ]
    bigger.sort(key=lambda row: int(row.get("review_count") or 0))
    for row in bigger:
        place_id = row.get("provider_record_id") or ""
        if place_id in taken:
            continue
        taken.add(place_id)
        picked.append(row)
        if len(picked) >= max_results:
            break
    return picked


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
