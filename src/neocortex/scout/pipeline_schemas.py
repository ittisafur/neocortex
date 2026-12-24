"""Pydantic models for Scout pipeline boundaries: LLM output, provider JSON,
JSON TEXT columns, and workflow payloads.

HTTP request models live with the route owner. These models are built at
import so they land in the Worker snapshot.
"""

from __future__ import annotations

import math
from typing import Annotated, Any

from pydantic import BeforeValidator, ConfigDict, TypeAdapter, ValidationError, model_validator

from neocortex.schemas import TolerantModel, load_json_column

# Snapshot: scout.routes imports research, which imports this module.
from neocortex.scout.enrichment import schemas as _enrichment_schemas  # noqa: F401

_SERVICE_CATEGORIES = frozenset(
    {
        "WEBSITE",
        "LEAD_CAPTURE",
        "BOOKING",
        "AI_CHATBOT",
        "AUTOMATION",
        "MARKETING_AUTOMATION",
        "CRM",
    }
)


def _clamp_conf(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    except OverflowError:
        raise
    return max(0.0, min(1.0, n))


def google_real(value: Any) -> Any:
    """A Places REAL field: junk text becomes 0; numbers stay numbers."""
    if not value:
        return 0
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else 0
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0
    return n if math.isfinite(n) else 0


def google_count(value: Any) -> Any:
    """A Places INTEGER count: junk text becomes 0."""
    if not value:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) else 0
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_bool(value: Any) -> bool:
    return bool(value)


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


LooseStr = Annotated[str, BeforeValidator(_as_str)]
LooseBool = Annotated[bool, BeforeValidator(_as_bool)]
LooseList = Annotated[list[Any], BeforeValidator(_as_list)]
GoogleReal = Annotated[float | int | bool, BeforeValidator(google_real)]
GoogleCount = Annotated[int | bool, BeforeValidator(google_count)]


class SignalsColumn(TolerantModel):
    """`business_research.signals_json`. Extra keys kept for scoring."""

    model_config = ConfigDict(extra="allow")

    website_title: LooseStr = ""
    meta_description: LooseStr = ""
    headings: LooseList | None = None
    has_contact_form: LooseBool = False
    has_booking: LooseBool = False
    has_chat: LooseBool = False
    has_online_payment: LooseBool = False
    has_analytics: LooseBool = False
    has_social_links: LooseBool = False
    has_phone_cta: LooseBool = False
    has_email_cta: LooseBool = False
    has_google_profile: LooseBool = False
    has_viewport_meta: LooseBool = False
    technology: LooseList | None = None
    evidence: LooseList | None = None
    contact_hits: LooseList | None = None
    detector_version: int | float | str | None = None
    page_text: dict[str, Any] | None = None


class AtlasIcpColumn(TolerantModel):
    """`campaigns.atlas_icp_json` and live ICP snapshots."""

    model_config = ConfigDict(extra="allow")

    target_industries: LooseList | None = None
    geographies: LooseList | None = None
    company_size_signals: LooseList | None = None
    disqualifiers: LooseList | None = None
    messaging_angles: LooseList | None = None


class AnalysisObservation(TolerantModel):
    statement: str = ""
    evidence: str = ""
    confidence: float = 0.0

    @model_validator(mode="before")
    @classmethod
    def coerce(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {"statement": ""}
        statement = str(data.get("statement") or data.get("text") or "").strip()
        if not statement:
            return {"statement": ""}
        return {
            "statement": statement,
            "evidence": str(data.get("evidence") or ""),
            "confidence": _clamp_conf(data.get("confidence")),
        }


class AnalysisPain(TolerantModel):
    category: str = ""
    title: str = ""
    description: str = ""
    evidence: str = ""
    confidence: float = 0.0

    @model_validator(mode="before")
    @classmethod
    def coerce(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {"title": ""}
        title = str(data.get("title") or "").strip()
        if not title:
            return {"title": ""}
        return {
            "category": str(data.get("category") or ""),
            "title": title,
            "description": str(data.get("description") or ""),
            "evidence": str(data.get("evidence") or ""),
            "confidence": _clamp_conf(data.get("confidence")),
        }


class AnalysisOpportunity(TolerantModel):
    service_category: str = "WEBSITE"
    title: str = ""
    description: str = ""
    evidence: str = ""
    confidence: float = 0.0

    @model_validator(mode="before")
    @classmethod
    def coerce(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {"title": ""}
        title = str(data.get("title") or "").strip()
        if not title:
            return {"title": ""}
        cat = str(data.get("service_category") or data.get("serviceCategory") or "").upper()
        if cat not in _SERVICE_CATEGORIES:
            cat = "WEBSITE"
        return {
            "service_category": cat,
            "title": title,
            "description": str(data.get("description") or ""),
            "evidence": str(data.get("evidence") or ""),
            "confidence": _clamp_conf(data.get("confidence")),
        }


class AnalysisIcpFit(TolerantModel):
    score: float = 0.0
    disqualified: bool = False
    reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def coerce(cls, data: Any) -> Any:
        if not isinstance(data, dict) or isinstance(data.get("score"), bool):
            raise ValueError("invalid icp_fit")
        try:
            score = float(data["score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("invalid icp_fit") from exc
        if score != score:
            raise ValueError("invalid icp_fit")
        return {
            "score": max(0.0, min(100.0, score)),
            "disqualified": data.get("disqualified") is True,
            "reason": str(data.get("reason") or "").strip()[:200],
        }


class AnalysisLlmOutput(TolerantModel):
    """Website-analysis LLM JSON after key aliases are applied."""

    summary: str = ""
    observations: Any = None
    pain_points: Any = None
    opportunities: Any = None
    icp_fit: Any = None

    @model_validator(mode="before")
    @classmethod
    def aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {
                "summary": "",
                "observations": [],
                "pain_points": [],
                "opportunities": [],
            }
        return {
            "summary": str(
                data.get("summary")
                or data.get("Summary")
                or data.get("analysis_summary")
                or ""
            ),
            "observations": data.get("observations") or data.get("Observations") or [],
            "pain_points": data.get("pain_points")
            or data.get("painPoints")
            or data.get("pains")
            or [],
            "opportunities": data.get("opportunities")
            or data.get("Opportunities")
            or data.get("opps")
            or [],
            "icp_fit": data.get("icp_fit"),
        }


class DossierLlmOutput(TolerantModel):
    angle: LooseStr = ""
    call_opener: LooseStr = ""
    email_snippet: LooseStr = ""
    talk_track: list[Any] | str | dict[str, Any] | None = None


class GoogleDisplayName(TolerantModel):
    text: str | int | float | bool | None = ""


class GoogleLocation(TolerantModel):
    latitude: GoogleReal = 0
    longitude: GoogleReal = 0


class GoogleAddressComponent(TolerantModel):
    longText: LooseStr = ""
    shortText: LooseStr = ""
    types: LooseList = []


class GooglePlacesSearchResponse(TolerantModel):
    places: list[Any] | str | dict[str, Any] | bool | int | float | None = None
    nextPageToken: Any = None


class GooglePlace(TolerantModel):
    id: str | int | float | None = None
    displayName: GoogleDisplayName | None = None
    formattedAddress: LooseStr = ""
    location: GoogleLocation | None = None
    types: LooseList = []
    nationalPhoneNumber: LooseStr = ""
    websiteUri: LooseStr = ""
    addressComponents: list[GoogleAddressComponent] | str | dict[str, Any] | None = None
    businessStatus: LooseStr = ""
    googleMapsUri: LooseStr = ""
    rating: GoogleReal = 0
    userRatingCount: GoogleCount = 0
    photos: list[Any] | dict[str, Any] | str | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_nested(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        display = out.get("displayName")
        if display is not None and not isinstance(display, dict):
            display.get("text")
        location = out.get("location")
        if location:
            if not isinstance(location, dict):
                location.get("latitude")
        components = out.get("addressComponents")
        if components:
            if not isinstance(components, list):
                # Keep today's iterate-then-AttributeError for a non-list.
                pass
            else:
                parsed_components = []
                for candidate in components:
                    if not isinstance(candidate, dict):
                        candidate.get("types")
                    parsed_components.append(candidate)
                out["addressComponents"] = parsed_components
        return out


class FirecrawlScrapeResponse(TolerantModel):
    success: bool | str | int | None = True
    data: dict[str, Any] | list[Any] | str | None = None


class FirecrawlPageData(TolerantModel):
    metadata: dict[str, Any] | list[Any] | str | None = None
    rawHtml: LooseStr = ""
    html: LooseStr = ""


class FirecrawlMetadata(TolerantModel):
    statusCode: int | float | str | None = None
    url: LooseStr = ""
    contentType: LooseStr = ""


class ExaSearchResponse(TolerantModel):
    results: LooseList = []


class TavilySearchResponse(TolerantModel):
    results: LooseList = []


class BraveWebResults(TolerantModel):
    results: LooseList = []


class BraveSearchResponse(TolerantModel):
    web: BraveWebResults | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_web(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        web = data.get("web")
        if isinstance(web, dict):
            return {**data, "web": BraveWebResults.model_validate(web)}
        return {**data, "web": None}


class SerpapiSearchResponse(TolerantModel):
    organic_results: LooseList = []
    error: LooseStr = ""


class SerperSearchResponse(TolerantModel):
    organic: LooseList = []


class DiscoveryWorkflowPayload(TolerantModel):
    campaign_id: str = ""
    job_id: str = ""
    max_results: int = 0


class BusinessWorkflowPayload(TolerantModel):
    business_id: str = ""
    force: bool = False
    campaign_id: str = ""


class DiscoveryCandidate(TolerantModel):
    provider: LooseStr = ""
    provider_record_id: str | int | float | None = ""
    name: str | int | float | None = ""
    address: LooseStr = ""
    city: LooseStr = ""
    state: LooseStr = ""
    country: LooseStr = ""
    postal_code: LooseStr = ""
    latitude: GoogleReal = 0
    longitude: GoogleReal = 0
    phone: LooseStr = ""
    website_url: LooseStr = ""
    domain: LooseStr = ""
    industry: LooseStr = ""
    business_status: LooseStr = ""
    google_maps_uri: LooseStr = ""
    rating: GoogleReal = 0
    review_count: GoogleCount = 0
    photo_count: GoogleCount = 0
    raw_reference: str | int | float | None = ""


JSON_OBJECT_ADAPTER = TypeAdapter(dict[str, Any])
JSON_LIST_ADAPTER = TypeAdapter(list[Any])
SIGNALS_ADAPTER = TypeAdapter(SignalsColumn)
ATLAS_ICP_ADAPTER = TypeAdapter(AtlasIcpColumn)
ANALYSIS_ADAPTER = TypeAdapter(AnalysisLlmOutput)
DOSSIER_ADAPTER = TypeAdapter(DossierLlmOutput)
GOOGLE_SEARCH_ADAPTER = TypeAdapter(GooglePlacesSearchResponse)
GOOGLE_PLACE_ADAPTER = TypeAdapter(GooglePlace)
FIRECRAWL_ADAPTER = TypeAdapter(FirecrawlScrapeResponse)
FIRECRAWL_PAGE_ADAPTER = TypeAdapter(FirecrawlPageData)
FIRECRAWL_META_ADAPTER = TypeAdapter(FirecrawlMetadata)
EXA_SEARCH_ADAPTER = TypeAdapter(ExaSearchResponse)
TAVILY_SEARCH_ADAPTER = TypeAdapter(TavilySearchResponse)
BRAVE_SEARCH_ADAPTER = TypeAdapter(BraveSearchResponse)
SERPAPI_SEARCH_ADAPTER = TypeAdapter(SerpapiSearchResponse)
SERPER_SEARCH_ADAPTER = TypeAdapter(SerperSearchResponse)
DISCOVERY_CANDIDATE_ADAPTER = TypeAdapter(DiscoveryCandidate)


def load_signals(raw: Any) -> dict[str, Any]:
    parsed = load_json_column(JSON_OBJECT_ADAPTER, raw if raw not in (None, "") else "{}", {})
    if not isinstance(parsed, dict) or not parsed:
        return {}
    return SIGNALS_ADAPTER.validate_python(parsed).model_dump()


def load_json_list(raw: Any, default: list[Any] | None = None) -> list[Any]:
    fallback = [] if default is None else default
    parsed = load_json_column(JSON_LIST_ADAPTER, raw if raw not in (None, "") else "[]", fallback)
    return parsed if isinstance(parsed, list) else fallback


def load_json_object(raw: Any) -> dict[str, Any]:
    parsed = load_json_column(JSON_OBJECT_ADAPTER, raw if raw not in (None, "") else "{}", {})
    if not isinstance(parsed, dict) or not parsed:
        return {}
    return ATLAS_ICP_ADAPTER.validate_python(parsed).model_dump()


def validate_analysis(raw: Any) -> dict[str, Any] | None:
    """Same accept/drop rules as the previous hand-rolled analysis validator."""
    shape = ANALYSIS_ADAPTER.validate_python(raw if isinstance(raw, dict) else {})
    summary = str(shape.summary or "").strip()
    if not summary:
        return None
    observations = []
    for item in shape.observations or []:
        parsed = AnalysisObservation.model_validate(item)
        if parsed.statement:
            observations.append(parsed.model_dump())
    pain_points = []
    for item in shape.pain_points or []:
        parsed = AnalysisPain.model_validate(item)
        if parsed.title:
            pain_points.append(parsed.model_dump())
    opportunities = []
    for item in shape.opportunities or []:
        parsed = AnalysisOpportunity.model_validate(item)
        if parsed.title:
            opportunities.append(parsed.model_dump())
    icp_fit = None
    try:
        icp_fit = AnalysisIcpFit.model_validate(
            raw.get("icp_fit") if isinstance(raw, dict) else None
        ).model_dump()
    except ValidationError:
        icp_fit = None
    return {
        "summary": summary,
        "observations": observations,
        "pain_points": pain_points,
        "opportunities": opportunities,
        "icp_fit": icp_fit,
    }
