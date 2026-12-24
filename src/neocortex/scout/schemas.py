"""Pydantic models for Scout CRM HTTP bodies, ICP JSON, and campaign columns.

HTTP models keep today's accept/reject set and messages. DB/ICP JSON is
tolerant: a bad optional field falls back the way the old parsers did.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, TypeAdapter, model_validator

from neocortex.api.deps import query_int
from neocortex.db.repos.lead_briefs import SERVICE_KEYS
from neocortex.schemas import StrictInput, TolerantModel, load_json_column
from neocortex.scout.geo import MAX_CAMPAIGN_CITIES
from neocortex.scout.geo_countries import COUNTRIES

_MAX_RESULTS_CEILING = 200
_BUSINESS_LIST_LIMIT_DEFAULT = 50
INDUSTRIES_ERROR = "industries must be a list of 1-5 names (1-120 chars each)"

# JSON TEXT columns and already-parsed ICP blobs.
JSON_VALUE = TypeAdapter(Any)


def load_campaign_json(raw: Any, default: Any) -> Any:
    """Parse a campaigns JSON TEXT column; `default` on empty or invalid."""
    return load_json_column(JSON_VALUE, raw, default)


def validate_geography(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Port of `GeographySchema`: country required, ISO-2, optional lists."""
    if not isinstance(raw, dict):
        return None, "geography must be an object"
    country = raw.get("country")
    if not country or not isinstance(country, str):
        return None, "geography.country required"
    code = country.strip().upper()
    if code not in COUNTRIES:
        return None, "geography.country must be an ISO 3166-1 alpha-2 code"
    states = raw.get("states") if raw.get("states") is not None else []
    cities_raw = raw.get("cities") if raw.get("cities") is not None else []
    if not isinstance(states, list) or not isinstance(cities_raw, list):
        return None, "geography.states/cities must be lists"
    if not all(isinstance(s, str) for s in states):
        return None, "geography.states must be strings"
    states = list(dict.fromkeys(s.strip() for s in states if s.strip()))

    city_states_raw = raw.get("city_states")
    if city_states_raw is None:
        city_states_raw = {}
    if not isinstance(city_states_raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in city_states_raw.items()
    ):
        return None, "geography.city_states must map city -> state"

    cities: list[str] = []
    city_states: dict[str, str] = {}
    for item in cities_raw:
        if isinstance(item, str):
            city, state = item.strip(), ""
        elif isinstance(item, dict) and isinstance(item.get("city"), str):
            city = item["city"].strip()
            state = item.get("state") if isinstance(item.get("state"), str) else ""
        else:
            return None, "geography.cities must be names or {city, state} objects"
        if not city:
            continue
        if city not in cities:
            cities.append(city)
        state = (state or city_states_raw.get(city) or "").strip()
        if state:
            city_states[city] = state
    if len(cities) > MAX_CAMPAIGN_CITIES:
        return None, f"geography.cities is limited to {MAX_CAMPAIGN_CITIES}"

    geography: dict[str, Any] = {"country": code, "states": states, "cities": cities}
    if city_states:
        geography["city_states"] = city_states
    return geography, ""


def clean_industries(raw: Any) -> list[str] | None:
    """Trim, collapse inner spaces, drop case-insensitive repeats. None if invalid."""
    if not isinstance(raw, list):
        return None
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            return None
        name = " ".join(item.split())
        if not name or len(name) > 120:
            return None
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(name)
    if not 1 <= len(cleaned) <= 5:
        return None
    return cleaned


def store_campaign_niches(
    niches: list[str], filters: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """One niche stores as today; two or more keep the list in filters."""
    stored = dict(filters)
    stored.pop("industries", None)
    if len(niches) >= 2:
        stored["industries"] = list(niches)
        return ", ".join(niches), stored
    return niches[0], stored


def validate_filters(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Port of `CampaignFiltersSchema` defaulting and max_results bounds."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return None, "filters must be an object"

    target_decision_makers = raw.get("target_decision_makers")
    if target_decision_makers is None:
        target_decision_makers = []
    target_services = raw.get("target_services")
    if target_services is None:
        target_services = []
    if not isinstance(target_decision_makers, list) or not isinstance(
        target_services, list
    ):
        return None, "filters.target_decision_makers/target_services must be lists"

    max_results = raw.get("max_results", 40)
    if max_results is None:
        max_results = 40
    if (
        not isinstance(max_results, int)
        or isinstance(max_results, bool)
        or not (1 <= max_results <= _MAX_RESULTS_CEILING)
    ):
        return None, f"filters.max_results must be an int in 1..{_MAX_RESULTS_CEILING}"

    return (
        {
            "target_decision_makers": target_decision_makers,
            "target_services": target_services,
            "max_results": max_results,
        },
        "",
    )


class CampaignListQuery(BaseModel):
    limit: query_int(_BUSINESS_LIST_LIMIT_DEFAULT) = _BUSINESS_LIST_LIMIT_DEFAULT


_VERDICTS = frozenset({"strong", "possible", "skip"})
_TRUE_FALSE = frozenset({"true", "false"})


def _optional_bool(raw: str, name: str) -> bool | None:
    if not raw:
        return None
    value = raw.strip().lower()
    if value not in _TRUE_FALSE:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def _optional_float(raw: str, name: str) -> float | None:
    if not raw:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if value != value:  # NaN
        raise ValueError(f"{name} must be a number")
    return value


def _optional_int(raw: str, name: str) -> int | None:
    if not raw:
        return None
    try:
        if "." in raw:
            raise ValueError
        return int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


class BusinessListQuery(BaseModel):
    campaign_id: str = ""
    industry: str = ""
    country: str = ""
    state: str = ""
    q: str = ""
    limit: query_int(_BUSINESS_LIST_LIMIT_DEFAULT) = _BUSINESS_LIST_LIMIT_DEFAULT
    offset: query_int(0) = 0
    verdict: str = ""
    service: str = ""
    has_website: str = ""
    has_phone: str = ""
    has_email: str = ""
    claimed: str = ""
    rating_min: str = ""
    rating_max: str = ""
    reviews_min: str = ""
    reviews_max: str = ""
    photos_min: str = ""
    photos_max: str = ""
    score_min: str = ""
    score_max: str = ""
    verdict_parsed: str = ""
    service_parsed: str = ""
    has_website_parsed: bool | None = None
    has_phone_parsed: bool | None = None
    has_email_parsed: bool | None = None
    claimed_parsed: bool | None = None
    rating_min_parsed: float | None = None
    rating_max_parsed: float | None = None
    reviews_min_parsed: int | None = None
    reviews_max_parsed: int | None = None
    photos_min_parsed: int | None = None
    photos_max_parsed: int | None = None
    score_min_parsed: float | None = None
    score_max_parsed: float | None = None

    @model_validator(mode="before")
    @classmethod
    def parse_filters(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        verdict = str(data.get("verdict") or "").strip().lower()
        if verdict and verdict not in _VERDICTS:
            raise ValueError("verdict must be strong, possible or skip")
        service = str(data.get("service") or "").strip().lower()
        if service and service not in SERVICE_KEYS:
            raise ValueError("service must be a known service key")
        return {
            **data,
            "verdict_parsed": verdict,
            "service_parsed": service,
            "has_website_parsed": _optional_bool(str(data.get("has_website") or ""), "has_website"),
            "has_phone_parsed": _optional_bool(str(data.get("has_phone") or ""), "has_phone"),
            "has_email_parsed": _optional_bool(str(data.get("has_email") or ""), "has_email"),
            "claimed_parsed": _optional_bool(str(data.get("claimed") or ""), "claimed"),
            "rating_min_parsed": _optional_float(str(data.get("rating_min") or ""), "rating_min"),
            "rating_max_parsed": _optional_float(str(data.get("rating_max") or ""), "rating_max"),
            "reviews_min_parsed": _optional_int(str(data.get("reviews_min") or ""), "reviews_min"),
            "reviews_max_parsed": _optional_int(str(data.get("reviews_max") or ""), "reviews_max"),
            "photos_min_parsed": _optional_int(str(data.get("photos_min") or ""), "photos_min"),
            "photos_max_parsed": _optional_int(str(data.get("photos_max") or ""), "photos_max"),
            "score_min_parsed": _optional_float(str(data.get("score_min") or ""), "score_min"),
            "score_max_parsed": _optional_float(str(data.get("score_max") or ""), "score_max"),
        }


class CreateCampaignBody(StrictInput):
    """POST /api/campaigns — checks in the old order, before the demo limiter."""

    name: Any = None
    industry: Any = None
    industries: Any = None
    geography: Any = None
    filters: Any = None
    description: Any = None
    geography_parsed: dict[str, Any] | None = None
    filters_parsed: dict[str, Any] | None = None
    description_parsed: str = ""
    industries_parsed: list[str] | None = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        name = data.get("name")
        industry = data.get("industry")
        if not name or not isinstance(name, str) or len(name) > 200:
            raise ValueError("name required (1-200 chars)")
        if "industries" in data:
            niches = clean_industries(data.get("industries"))
            if niches is None:
                raise ValueError(INDUSTRIES_ERROR)
        else:
            if not industry or not isinstance(industry, str) or len(industry) > 120:
                raise ValueError("industry required (1-120 chars)")
            niches = [industry]
        geography, geo_error = validate_geography(data.get("geography"))
        if geography is None:
            raise ValueError(geo_error)
        filters, filters_error = validate_filters(data.get("filters"))
        if filters is None:
            raise ValueError(filters_error)
        description = data.get("description") or ""
        if not isinstance(description, str) or len(description) > 2000:
            raise ValueError("description must be a string up to 2000 chars")
        return {
            **data,
            "geography_parsed": geography,
            "filters_parsed": filters,
            "description_parsed": description,
            "industries_parsed": niches,
        }


class DiscoverCampaignBody(StrictInput):
    """POST /api/campaigns/{id}/discover — bad JSON is treated as {}."""

    max_results: Any = None
    max_results_resolved: int = 0

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        max_results = data.get("max_results")
        if max_results is not None:
            if (
                not isinstance(max_results, int)
                or isinstance(max_results, bool)
                or not (1 <= max_results <= _MAX_RESULTS_CEILING)
            ):
                raise ValueError(
                    f"max_results must be an int in 1..{_MAX_RESULTS_CEILING}"
                )
            resolved = max_results
        else:
            resolved = 0
        return {**data, "max_results_resolved": resolved}


class ForceBody(StrictInput):
    """POST bodies whose only field is a truthy `force` flag."""

    force: Any = False

    @property
    def force_flag(self) -> bool:
        return bool(self.force)


class PitchBody(StrictInput):
    """POST /api/businesses/{id}/pitch."""

    angle_id: Any = None

    @model_validator(mode="before")
    @classmethod
    def require_angle(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        angle_id = data.get("angle_id")
        if not angle_id or not isinstance(angle_id, str) or not angle_id.strip():
            raise ValueError("angle_id required")
        return {**data, "angle_id": angle_id.strip()}

    @property
    def angle_id_str(self) -> str:
        return str(self.angle_id or "")


class DossierBody(StrictInput):
    force: Any = False
    campaign_id: Any = None

    @property
    def force_flag(self) -> bool:
        return bool(self.force)

    @property
    def campaign_id_str(self) -> str:
        return str(self.campaign_id or "")


class HandoffBody(StrictInput):
    """POST /api/businesses/{id}/handoff."""

    pain_points: Any = None
    qualification_questions: Any = None
    dossier_id: Any = None
    campaign_id: Any = None
    company_profile_id: Any = None
    phone: Any = None
    lead_name: Any = None
    company_name: Any = None
    call_opener: Any = None
    messaging_angle: Any = None
    consent_ref: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        pain_points = data.get("pain_points")
        if pain_points is not None and not isinstance(pain_points, list):
            raise ValueError("pain_points must be a list")
        qualification_questions = data.get("qualification_questions")
        if qualification_questions is not None and not isinstance(
            qualification_questions, list
        ):
            raise ValueError("qualification_questions must be a list")
        return data


class IcpImportBody(StrictInput):
    """POST /api/campaigns/from-icp — industry is checked after the 429."""

    icp_id: Any = None
    name: Any = None
    industry: Any = None
    industries: Any = None
    industries_given: bool = False
    allow_draft: Any = False

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        icp_id = data.get("icp_id")
        if not icp_id or not isinstance(icp_id, str):
            raise ValueError("icp_id required")
        name = data.get("name")
        if name is not None and (
            not isinstance(name, str) or not name.strip() or len(name) > 200
        ):
            raise ValueError("name must be a non-empty string (1-200 chars)")
        return {**data, "industries_given": "industries" in data}


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


class IcpGeographyHint(TolerantModel):
    country: str | None = None
    state: str | None = None
    city: str | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        return {
            "country": _as_optional_str(data.get("country")) if data.get("country") else None,
            "state": _as_optional_str(data.get("state")) if data.get("state") else None,
            "city": _as_optional_str(data.get("city")) if data.get("city") else None,
        }


class IcpDiscoveryHints(TolerantModel):
    industries: list[str] = []
    max_results_per_campaign: int | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        raw = data.get("max_results_per_campaign")
        max_results = (
            raw if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else None
        )
        return {
            "industries": _as_str_list(data.get("industries")),
            "max_results_per_campaign": max_results,
        }


class IcpBody(TolerantModel):
    """Atlas ICP JSON stored on `icps.icp_json` / campaign `atlas_icp_json`."""

    geographies: list[IcpGeographyHint] = []
    discovery_hints: IcpDiscoveryHints = IcpDiscoveryHints()
    target_industries: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def coerce_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        geos = data.get("geographies")
        hints = data.get("discovery_hints")
        return {
            "geographies": (
                [item for item in geos if isinstance(item, dict)]
                if isinstance(geos, list)
                else []
            ),
            "discovery_hints": hints if isinstance(hints, dict) else {},
            "target_industries": _as_str_list(data.get("target_industries")),
        }


class DossierContact(TolerantModel):
    phone: Any = None
    fullName: Any = None
    full_name: Any = None


class DossierSnapshot(TolerantModel):
    qualification_questions: Any = None
