"""Foursquare Places: backup business source.

Docs: https://docs.foursquare.com/fsq-developers-places/reference/place-search
"""

from __future__ import annotations

from urllib.parse import urlencode

from workers import fetch

from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.free_tier import spend
from neocortex.scout.geo import country_name, to_iso2
from neocortex.scout.enrichment.schemas import FOURSQUARE_PLACE, parse_foursquare
from neocortex.scout.providers.geoapify import BackupSource, business, number, obj, rows, text

SEARCH_URL = "https://places-api.foursquare.com/places/search"
API_VERSION = "2025-06-17"
MAX_PLACES_PER_REQUEST = 50

# Pro fields only. One Premium field (rating, stats, hours, photos, ...) moves
# the whole call to the Premium price, which has no free calls.
PRO_FIELDS = ",".join(
    [
        "fsq_place_id",
        "name",
        "categories",
        "location",
        "latitude",
        "longitude",
        "tel",
        "website",
        "date_closed",
        "unresolved_flags",
    ]
)


def _map_place(place: dict, industry: str) -> dict:
    parsed = FOURSQUARE_PLACE.validate_python(place)
    # Flags mark places reported as closed, duplicate, private or non-existent.
    if parsed.date_closed or parsed.unresolved_flags:
        return {}
    location = obj(parsed.location)
    return business(
        "foursquare",
        parsed.fsq_place_id,
        parsed.name,
        parsed.website,
        address=text(location.get("formatted_address")) or text(location.get("address")),
        city=text(location.get("locality")) or text(location.get("post_town")),
        state=text(location.get("region")),
        country=to_iso2(location.get("country")) or "",
        postal_code=text(location.get("postcode")),
        latitude=number(parsed.latitude),
        longitude=number(parsed.longitude),
        phone=text(parsed.tel),
        industry=industry,
        types=[t for t in (text(c.get("name")) for c in rows(parsed.categories)) if t],
    )


class FoursquareProvider(BackupSource):
    name = "foursquare"
    label = "Foursquare"

    async def _search_area(
        self, industry: str, city: str, state: str, country: str, limit: int
    ) -> list[dict]:
        api_key = self._api_key
        params = {
            "query": industry,
            "near": ", ".join(p for p in (city, state, country_name(country)) if p),
            "fields": PRO_FIELDS,
            "limit": str(min(limit, MAX_PLACES_PER_REQUEST)),
        }
        await spend(self._env, self.name)
        res = await fetch(
            f"{SEARCH_URL}?{urlencode(params)}",
            method="GET",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
                "X-Places-Api-Version": API_VERSION,
            },
        )
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"Foursquare HTTP {res.status}{await error_detail(res, api_key)}", res.status
            )
        data = parse_foursquare(await res.json())
        return [_map_place(place, industry) for place in rows(data.results)]
