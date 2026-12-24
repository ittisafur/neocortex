"""Google Maps listings through an Apify actor: the last, dollar-priced source.

Docs: https://docs.apify.com/api/v2/actor-run-sync-get-dataset-items-post and
https://apify.com/compass/google-maps-extractor

The actor is the smaller sibling of `compass/crawler-google-places`. That one
costs $0.004 instead of $0.005 per place, but refuses a run whose charge limit
is under $0.50, so a small run could not be capped at what was booked.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.free_tier import spend
from neocortex.scout.enrichment.schemas import APIFY_PLACE, parse_apify_items
from neocortex.scout.providers.geoapify import BackupSource, business, number, obj, rows, text

RUN_URL = (
    "https://api.apify.com/v2/actors/compass~google-maps-extractor/run-sync-get-dataset-items"
)
# Free-plan prices; paid plans pay less per place.
USD_PER_PLACE = 0.005
# Charged per GB of memory, so the memory is fixed at 1 GB below.
USD_PER_START = 0.00005
MEMORY_MB = 1024
MAX_PLACES_PER_RUN = 50
# The endpoint gives up at 300 s while the run would go on charging.
RUN_TIMEOUT_SECONDS = 150


def _map_place(place: dict, industry: str) -> dict:
    parsed = APIFY_PLACE.validate_python(place)
    # Dropped here because the actor's own `skipClosedPlaces` costs extra.
    if parsed.permanentlyClosed is True:
        return {}
    location = obj(parsed.location)
    categories = parsed.categories
    return business(
        "apify",
        parsed.placeId,
        parsed.title,
        parsed.website,
        address=text(parsed.address),
        city=text(parsed.city),
        state=text(parsed.state),
        country=text(parsed.countryCode).upper(),
        postal_code=text(parsed.postalCode),
        latitude=number(location.get("lat")),
        longitude=number(location.get("lng")),
        phone=text(parsed.phone) or text(parsed.phoneUnformatted),
        industry=industry,
        types=[c for c in categories if isinstance(c, str)]
        if isinstance(categories, list)
        else [],
        business_status="CLOSED_TEMPORARILY"
        if parsed.temporarilyClosed is True
        else "OPERATIONAL",
        google_maps_uri=text(parsed.url),
        rating=number(parsed.totalScore),
        review_count=int(number(parsed.reviewsCount)),
        photo_count=int(number(parsed.imagesCount)),
    )


class ApifyPlacesProvider(BackupSource):
    name = "apify"
    label = "Google Maps (Apify)"
    # Runs are slow, and all of them share one 10-minute workflow step.
    max_areas = 2

    async def _search_area(
        self, industry: str, city: str, state: str, country: str, limit: int
    ) -> list[dict]:
        api_key = self._api_key
        limit = min(limit, MAX_PLACES_PER_RUN)
        max_usd = round(USD_PER_START + limit * USD_PER_PLACE, 5)
        area = {"countryCode": country.lower(), "state": state, "city": city}
        # Every paid add-on (contacts, leads, details, filters) is off by default.
        body = {
            "searchStringsArray": [industry],
            "maxCrawledPlacesPerSearch": limit,
            "language": "en",
            **{key: value for key, value in area.items() if value},
        }
        # `maxItems` only applies to pay-per-result actors; this one is pay-per-event.
        params = {
            "maxTotalChargeUsd": f"{max_usd:.5f}",
            "memory": str(MEMORY_MB),
            "timeout": str(RUN_TIMEOUT_SECONDS),
        }
        await spend(self._env, self.name, max_usd)
        res = await fetch(
            f"{RUN_URL}?{urlencode(params)}",
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            body=json.dumps(body),
        )
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"Apify HTTP {res.status}{await error_detail(res, api_key)}", res.status
            )
        payload = parse_apify_items(await res.json())
        return [_map_place(place, industry) for place in rows(payload)]
