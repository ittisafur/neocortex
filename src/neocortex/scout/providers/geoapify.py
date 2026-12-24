"""Geoapify Places: backup business source built on OpenStreetMap data.

Docs: https://apidocs.geoapify.com/docs/places/ and
https://apidocs.geoapify.com/docs/geocoding/forward-geocoding/

`BackupSource` and the small cleaning helpers below are shared with the other
backup sources (`foursquare`, `apify`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode

from workers import fetch

from neocortex.obs import log_error
from neocortex.scout.enrichment.types import ProviderRotateError, error_detail
from neocortex.scout.free_tier import FREE_TIERS, is_configured, secret, spend
from neocortex.scout.geo import country_name, to_iso2
from neocortex.scout.normalize import normalize_domain
from neocortex.scout.enrichment.schemas import GEOAPIFY_PLACE, parse_geoapify
from neocortex.scout.providers.google_places import _city_pairs

GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
PLACES_URL = "https://api.geoapify.com/v2/places"
MAX_PLACES_PER_REQUEST = 500
PLACES_PER_CREDIT = 20


def text(value: Any) -> str:
    """A string or number as stripped text; anything else is `""`."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    return str(value).strip()


def number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value if math.isfinite(value) else 0


def obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def rows(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def business(provider: str, record_id: Any, name: Any, website: Any, **fields: Any) -> dict:
    """The dict shape of `google_places.map_place`; `{}` without id or name."""
    record_id, name = text(record_id), text(name)
    if not record_id or not name:
        return {}
    website = text(website)
    try:
        is_url = website.lower().startswith(("http://", "https://"))
        domain = normalize_domain(website) if is_url else ""
    except ValueError:  # e.g. "http://[broken"
        domain = ""
    return {
        "provider": provider,
        "provider_record_id": record_id,
        "name": name,
        "address": "",
        "city": "",
        "state": "",
        "country": "",
        "postal_code": "",
        "latitude": 0,
        "longitude": 0,
        "phone": "",
        "website_url": website if domain else "",
        "domain": domain,
        "industry": "",
        "types": [],
        "business_status": "",
        "google_maps_uri": "",
        "rating": 0,
        "review_count": 0,
        "photo_count": 0,
        "raw_reference": record_id,
        **fields,
    }


class BackupSource:
    """Searches one area at a time until `max_results` businesses are found."""

    name = ""
    label = ""
    max_areas = 50

    def __init__(self, env: Any) -> None:
        self._env = env

    def is_configured(self) -> bool:
        return is_configured(self._env, self.name)

    @property
    def _api_key(self) -> str:
        return secret(self._env, FREE_TIERS[self.name].secret)

    async def search_businesses(
        self,
        *,
        industry: str,
        geography: dict,
        max_results: int,
        on_progress: Callable[[dict], Awaitable[None]] | None = None,
    ) -> list[dict]:
        industry = text(industry)
        if not self.is_configured() or not industry:
            return []

        country = to_iso2(geography.get("country")) or ""
        states = [s for s in (geography.get("states") or []) if isinstance(s, str) and s]
        areas = _city_pairs(geography) or [("", state) for state in states] or [("", "")]
        results: dict[str, dict] = {}

        for city, state in areas[: self.max_areas]:
            if len(results) >= max_results:
                break
            # Without a place the APIs fall back to the caller's IP or the world.
            if not (city or state or country):
                continue
            if on_progress:
                area = city or state or country_name(country)
                await on_progress(
                    {
                        "stage": "searching_places",
                        "provider": self.name,
                        "detail": f"Searching {self.label} · {area}",
                    }
                )
            try:
                found = await self._search_area(
                    industry, city, state, country, max_results - len(results)
                )
            except ProviderRotateError as exc:
                if not results:
                    raise
                # Keep what this run already paid for.
                log_error("discovery_source_stopped", exc, provider=self.name)
                break
            for item in found:
                # A known country that isn't the requested one is a wrong match.
                if item and not (country and item["country"] and item["country"] != country):
                    results.setdefault(item["provider_record_id"], item)

        return list(results.values())[: max(0, max_results)]

    async def _search_area(
        self, industry: str, city: str, state: str, country: str, limit: int
    ) -> list[dict]:
        raise NotImplementedError


# Industry wording -> Geoapify categories, first match wins. Only add a line
# when the category means that trade: a near miss returns unrelated businesses.
_CATEGORIES: tuple[tuple[str, str], ...] = (
    (r"software|saas\b|it (services?|support|compan|consult)|managed it|web (design|develop)",
     "office.it"),
    (r"orthodont", "healthcare.dentist.orthodontics"),
    (r"dental|dentist", "healthcare.dentist"),
    (r"dermatolog", "healthcare.clinic_or_praxis.dermatology"),
    (r"cardiolog", "healthcare.clinic_or_praxis.cardiology"),
    (r"pa?ediatric", "healthcare.clinic_or_praxis.paediatrics"),
    (r"veterinar|vets?\b|animal hospital", "pet.veterinary"),
    (r"pet (groom|sit|service)|dog groom", "pet.service"),
    (r"pet (shop|store)", "pet.shop"),
    (r"optician|optometr", "commercial.health_and_beauty.optician"),
    (r"pharmac", "healthcare.pharmacy"),
    (r"hospitals?\b", "healthcare.hospital"),
    (r"medical (clinic|practice|cent)|doctor|physician|family medicine",
     "healthcare.clinic_or_praxis"),
    (r"law (firm|office)|lawyer|attorney|solicitor|legal services?", "office.lawyer"),
    (r"notary", "office.notary"),
    (r"(real estate |wedding )?photograph", "service.photographer"),
    (r"real estate|realtor|estate agen", "office.estate_agent,service.estate_agent"),
    (r"tax (advis|prepar|service|consult)", "office.tax_advisor,office.accountant"),
    (r"accountan|accounting|bookkeep|cpas?\b", "office.accountant"),
    (r"insurance", "office.insurance"),
    (r"financial (advis|plan)|wealth manage", "office.financial_advisor"),
    (r"banks?\b", "service.financial.bank"),
    (r"architect", "office.architect"),
    (r"advertising|marketing|digital agenc", "office.advertising_agency"),
    (r"recruit|staffing|employment agenc", "office.employment_agency"),
    (r"management consult|business consult|consulting (firm|compan)", "office.consulting"),
    (r"coworking|co-working", "office.coworking"),
    (r"logistics|freight", "office.logistics"),
    (r"travel agen", "office.travel_agent,service.travel_agency"),
    (r"electrician|electrical contract", "service.electrician"),
    (r"carpent", "service.carpenter"),
    (r"locksmith", "service.locksmith"),
    (r"funeral", "service.funeral_directors"),
    (r"tailor", "service.tailor"),
    (r"dry clean", "service.cleaning.dry_cleaning"),
    (r"laundr", "service.cleaning.laundry"),
    (r"hair (salon|stylist|dress)|hairdress|barber", "service.beauty.hairdresser"),
    (r"massage", "service.beauty.massage"),
    (r"tattoo", "service.beauty.tattoo"),
    (r"(day )?spas?\b", "service.beauty.spa"),
    (r"beauty (salon|parlou?r|clinic)|nail salon", "service.beauty"),
    (r"motorcycle repair", "service.vehicle.repair.motorcycle"),
    (r"(auto|car|automotive|vehicle) (repair|body|service|mechanic)|mechanics?\b",
     "service.vehicle.repair.car"),
    (r"car wash", "service.vehicle.car_wash"),
    (r"car (rental|hire)", "rental.car"),
    (r"(self )?storage (facilit|unit|compan)|self storage", "rental.storage"),
    (r"driving school", "education.driving_school"),
    (r"language school", "education.language_school"),
    (r"music school", "education.music_school"),
    (r"day ?care|child ?care|preschool|kindergarten|nurser(y|ies) school", "childcare"),
    (r"gyms?\b|fitness", "sport.fitness.gym,sport.fitness.fitness_centre"),
    (r"martial arts|dojo", "sport.dojo"),
    (r"(event|wedding) venue", "activity.events_venue"),
    (r"motel", "accommodation.motel"),
    (r"hostel", "accommodation.hostel"),
    (r"guest ?house|bed (and|&) breakfast", "accommodation.guest_house"),
    (r"hotel", "accommodation.hotel"),
    (r"pizz", "catering.restaurant.pizza,catering.fast_food.pizza"),
    (r"fast food", "catering.fast_food"),
    (r"coffee ?(shop|house)|caf[eé]s?\b", "catering.cafe"),
    (r"(bars?|pubs?)\b", "catering.bar,catering.pub"),
    (r"brewer", "production.brewery"),
    (r"winer", "production.winery"),
    (r"baker", "commercial.food_and_drink.bakery"),
    (r"butcher", "commercial.food_and_drink.butcher"),
    (r"supermarket|grocer", "commercial.supermarket"),
    (r"florist|flower shop", "commercial.florist"),
    (r"jewel", "commercial.jewelry"),
    (r"furniture (store|shop)", "commercial.furniture_and_interior"),
    (r"book ?(store|shop)", "commercial.books"),
    (r"(clothing|clothes) (store|shop)|boutique", "commercial.clothing"),
    (r"(bicycle|bike) (store|shop)", "commercial.outdoor_and_sport.bicycle"),
    (r"hardware store", "commercial.houseware_and_hardware.hardware_and_tools"),
    (r"garden cent", "commercial.garden"),
)
_CUISINE = re.compile(
    r"\b(american|asian|brazilian|chinese|french|greek|indian|italian|japanese|korean"
    r"|lebanese|mediterranean|mexican|seafood|spanish|sushi|thai|turkish|vietnamese)\b"
)
# "Dental supply company" sells to dentists; it isn't one.
_SELLS_TO_TRADE = re.compile(
    r"\b(suppl(y|ies|iers?)|wholesal\w*|distribut\w*|manufactur\w*|equipment|labs?|laborator\w*)\b"
)

# Trades OpenStreetMap has but Geoapify has no category for. They are found by
# a word in the business name, which `_map_place` checks again.
_NAME_WORDS: tuple[tuple[str, str], ...] = (
    (r"hvac|heating|air condition", "hvac"),
    (r"plumb", "plumbing"),
    (r"roof", "roofing"),
    (r"landscap", "landscaping"),
    (r"pest control|exterminat", "pest control"),
    (r"(clean|janitorial|maid)", "cleaning"),
    (r"paint(ing|er)", "painting"),
    (r"mov(ing|ers) (compan|service)|movers\b", "moving"),
)
_NAME_CATEGORIES = "service,office,commercial"


def match_industry(industry: str) -> tuple[str, str]:
    """`(categories, name word)` for free text; `("", "")` when nothing fits."""
    wording = " ".join(industry.lower().split())
    if _SELLS_TO_TRADE.search(wording):
        return "", ""
    for pattern, categories in _CATEGORIES:
        if re.search(rf"\b(?:{pattern})", wording):
            return categories, ""
    if re.search(r"\brestaurants?\b", wording):
        cuisine = _CUISINE.search(wording)
        return "catering.restaurant" + (f".{cuisine[1]}" if cuisine else ""), ""
    for pattern, word in _NAME_WORDS:
        if re.search(rf"\b(?:{pattern})", wording):
            return _NAME_CATEGORIES, word
    return "", ""


def _map_place(place: dict, industry: str, name_word: str) -> dict:
    parsed = GEOAPIFY_PLACE.validate_python(place)
    datasource = parsed.datasource
    raw = obj(obj(datasource).get("raw"))
    name = text(parsed.name)
    if parsed.disused is True or name_word not in name.lower():
        return {}
    website = next(
        (
            url
            for url in map(
                text, (parsed.website, raw.get("website"), raw.get("contact:website"))
            )
            if url
        ),
        "",
    )
    contact_phone = obj(parsed.contact).get("phone")
    phone = (
        text(contact_phone)
        or text(raw.get("phone"))
        or text(raw.get("contact:phone"))
    )
    categories = parsed.categories
    return business(
        "geoapify",
        parsed.place_id,
        name,
        website,
        address=text(parsed.formatted),
        city=text(parsed.city),
        state=text(parsed.state_code) or text(parsed.state),
        country=text(parsed.country_code).upper(),
        postal_code=text(parsed.postcode),
        latitude=number(parsed.lat),
        longitude=number(parsed.lon),
        # OpenStreetMap separates several numbers with ";".
        phone=phone.split(";")[0].strip(),
        industry=industry,
        types=[c for c in categories if isinstance(c, str)]
        if isinstance(categories, list)
        else [],
    )


class GeoapifyProvider(BackupSource):
    name = "geoapify"
    label = "Geoapify"

    async def _search_area(
        self, industry: str, city: str, state: str, country: str, limit: int
    ) -> list[dict]:
        categories, name_word = match_industry(industry)
        if not categories:
            return []
        area_id = await self._area_id(city, state, country)
        if not area_id:
            return []

        limit = min(limit, MAX_PLACES_PER_REQUEST)
        params = {
            "categories": categories,
            "conditions": "named",
            "filter": f"place:{area_id}",
            "limit": str(limit),
            "lang": "en",
        }
        if name_word:
            params["name"] = name_word
        data = await self._get(PLACES_URL, params, math.ceil(limit / PLACES_PER_CREDIT))
        return [
            _map_place(obj(feature.get("properties")), industry, name_word)
            for feature in rows(data.features)
        ]

    async def _area_id(self, city: str, state: str, country: str) -> str:
        """Geoapify's id for the area's boundary; `""` when it isn't found."""
        params = {
            "text": ", ".join(p for p in (city, state, country_name(country)) if p),
            "type": "city" if city else "state" if state else "country",
            "format": "json",
            "limit": "1",
            "lang": "en",
        }
        if country:
            params["filter"] = f"countrycode:{country.lower()}"
        data = await self._get(GEOCODE_URL, params, 1)
        match = next(iter(rows(data.results)), {})
        parsed = match if not isinstance(match, dict) else match
        country_code = parsed.get("country_code") if isinstance(parsed, dict) else getattr(parsed, "country_code", "")
        place_id = parsed.get("place_id") if isinstance(parsed, dict) else getattr(parsed, "place_id", "")
        if country and text(country_code).upper() != country:
            return ""
        return text(place_id)

    async def _get(self, url: str, params: dict[str, str], credits: int):
        api_key = self._api_key
        await spend(self._env, self.name, credits)
        res = await fetch(
            f"{url}?{urlencode(params)}", method="GET", headers={"x-api-key": api_key}
        )
        if not (200 <= res.status < 300):
            raise ProviderRotateError(
                f"Geoapify HTTP {res.status}{await error_detail(res, api_key)}", res.status
            )
        return parse_geoapify(await res.json())
