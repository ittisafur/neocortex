"""Pydantic models for enrichment provider JSON and finder payloads."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, ConfigDict, TypeAdapter

from neocortex.schemas import TolerantModel


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _textish(value: Any) -> str | int | float:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    return value


def _numberish(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value


LooseStr = Annotated[str, BeforeValidator(_as_str)]
LooseList = Annotated[list[Any], BeforeValidator(_as_list)]
LooseDict = Annotated[dict[str, Any], BeforeValidator(_as_dict)]
Textish = Annotated[str | int | float, BeforeValidator(_textish)]
Numberish = Annotated[int | float, BeforeValidator(_numberish)]


class HunterEmailRow(TolerantModel):
    first_name: LooseStr = ""
    last_name: LooseStr = ""
    position: LooseStr = ""
    value: LooseStr = ""
    phone_number: LooseStr = ""
    linkedin: LooseStr = ""
    confidence: int | float | bool | str | None = None


class HunterEnvelope(TolerantModel):
    data: LooseDict | None = None


class HunterData(TolerantModel):
    emails: LooseList = []
    email: LooseStr = ""
    score: int | float | bool | str | None = None
    position: LooseStr = ""
    linkedin_url: LooseStr = ""


class TombaEmailRow(TolerantModel):
    first_name: LooseStr = ""
    last_name: LooseStr = ""
    full_name: LooseStr = ""
    position: LooseStr = ""
    email: LooseStr = ""
    linkedin: LooseStr = ""
    score: int | float | bool | str | None = None


class TombaEnvelope(TolerantModel):
    data: LooseDict | None = None


class TombaData(TolerantModel):
    emails: LooseList = []
    email: LooseStr = ""
    score: int | float | bool | str | None = None
    position: LooseStr = ""
    linkedin: LooseStr = ""


class PdlSearchResponse(TolerantModel):
    data: list[Any] | str | dict[str, Any] | None = None


class PdlPerson(TolerantModel):
    full_name: LooseStr = ""
    first_name: LooseStr = ""
    last_name: LooseStr = ""
    job_title: LooseStr = ""
    work_email: LooseStr = ""
    mobile_phone: LooseStr = ""
    linkedin_url: LooseStr = ""


class ZeroBounceResponse(TolerantModel):
    error: str | int | float | bool | dict[str, Any] | list[Any] | None = None
    status: str | int | float | bool | None = None
    sub_status: str | int | float | bool | None = None


class MillionVerifierResponse(TolerantModel):
    error: str | int | float | bool | dict[str, Any] | list[Any] | None = None
    result: str | int | float | bool | None = None


class TregResponse(TolerantModel):
    model_config = ConfigDict(extra="allow")

    output: dict[str, Any] | list[Any] | str | None = None
    data: list[Any] | str | dict[str, Any] | None = None


class TregEmailOutput(TolerantModel):
    email: LooseStr = ""
    confidence: int | float | bool | None = None


class TregVerifyOutput(TolerantModel):
    status: str | int | float | bool | None = None
    valid: bool | str | int | None = None


class TregPerson(TolerantModel):
    name: LooseStr = ""
    email: dict[str, Any] | str | None = None
    linkedin: LooseStr = ""
    title: LooseStr = ""


class VerifaliaResponse(TolerantModel):
    overview: LooseDict | None = None
    entries: LooseDict | None = None


class VerifaliaOverview(TolerantModel):
    id: LooseStr = ""
    status: LooseStr = ""


class VerifaliaEntries(TolerantModel):
    data: list[Any] | str | dict[str, Any] | None = None


class VerifaliaEntry(TolerantModel):
    status: str | int | dict[str, Any] | list[Any] | bool | None = None
    classification: str | int | dict[str, Any] | list[Any] | bool | None = None


class FoursquareSearchResponse(TolerantModel):
    results: LooseList = []


class FoursquarePlace(TolerantModel):
    fsq_place_id: Textish = ""
    name: Textish = ""
    categories: LooseList = []
    location: LooseDict = {}
    latitude: Numberish = 0
    longitude: Numberish = 0
    tel: Textish = ""
    website: Textish = ""
    date_closed: str | int | float | bool | list[Any] | dict[str, Any] | None = None
    unresolved_flags: list[Any] | str | dict[str, Any] | bool | int | float | None = None


class GeoapifyDatasourceRaw(TolerantModel):
    model_config = ConfigDict(extra="allow")

    website: Textish = ""
    phone: Textish = ""


class GeoapifyDatasource(TolerantModel):
    raw: GeoapifyDatasourceRaw | dict[str, Any] | None = None


class GeoapifyContact(TolerantModel):
    phone: Textish = ""


class GeoapifyPlace(TolerantModel):
    model_config = ConfigDict(extra="allow")

    place_id: Textish = ""
    name: Textish = ""
    website: Textish = ""
    formatted: Textish = ""
    city: Textish = ""
    state_code: Textish = ""
    state: Textish = ""
    country_code: Textish = ""
    postcode: Textish = ""
    lat: Numberish = 0
    lon: Numberish = 0
    categories: LooseList = []
    disused: bool | str | int | list[Any] | dict[str, Any] | None = None
    datasource: LooseDict = {}
    contact: LooseDict = {}


class GeoapifyFeature(TolerantModel):
    properties: GeoapifyPlace | dict[str, Any] | None = None


class GeoapifyResult(TolerantModel):
    place_id: Textish = ""
    country_code: Textish = ""


class GeoapifyResponse(TolerantModel):
    results: LooseList = []
    features: LooseList = []


class ApifyPlace(TolerantModel):
    placeId: Textish = ""
    title: Textish = ""
    address: Textish = ""
    city: Textish = ""
    state: Textish = ""
    postalCode: Textish = ""
    countryCode: Textish = ""
    website: Textish = ""
    phone: Textish = ""
    phoneUnformatted: Textish = ""
    location: LooseDict = {}
    totalScore: Numberish = 0
    reviewsCount: Numberish = 0
    imagesCount: Numberish = 0
    categories: LooseList = []
    permanentlyClosed: bool | str | int | list[Any] | dict[str, Any] | None = None
    temporarilyClosed: bool | str | int | list[Any] | dict[str, Any] | None = None
    url: Textish = ""


class EnrichmentInput(TolerantModel):
    domain: LooseStr = ""
    company_name: LooseStr = ""
    titles: list[Any] | str | None = None
    location: LooseStr = ""
    evidence: list[Any] | str | None = None
    contact_hits: list[Any] | dict[str, Any] | str | None = None
    business_phone: LooseStr = ""
    website_only: bool | str | int | None = False
    known_people: list[Any] | str | None = None


HUNTER_ENVELOPE = TypeAdapter(HunterEnvelope)
HUNTER_DATA = TypeAdapter(HunterData)
HUNTER_ROW = TypeAdapter(HunterEmailRow)
TOMBA_ENVELOPE = TypeAdapter(TombaEnvelope)
TOMBA_DATA = TypeAdapter(TombaData)
TOMBA_ROW = TypeAdapter(TombaEmailRow)
PDL_SEARCH = TypeAdapter(PdlSearchResponse)
PDL_PERSON = TypeAdapter(PdlPerson)
ZEROBOUNCE = TypeAdapter(ZeroBounceResponse)
MILLIONVERIFIER = TypeAdapter(MillionVerifierResponse)
TREG = TypeAdapter(TregResponse)
TREG_EMAIL = TypeAdapter(TregEmailOutput)
TREG_VERIFY = TypeAdapter(TregVerifyOutput)
TREG_PERSON = TypeAdapter(TregPerson)
VERIFALIA = TypeAdapter(VerifaliaResponse)
VERIFALIA_OVERVIEW = TypeAdapter(VerifaliaOverview)
VERIFALIA_ENTRIES = TypeAdapter(VerifaliaEntries)
VERIFALIA_ENTRY = TypeAdapter(VerifaliaEntry)
FOURSQUARE = TypeAdapter(FoursquareSearchResponse)
FOURSQUARE_PLACE = TypeAdapter(FoursquarePlace)
GEOAPIFY = TypeAdapter(GeoapifyResponse)
GEOAPIFY_PLACE = TypeAdapter(GeoapifyPlace)
GEOAPIFY_FEATURE = TypeAdapter(GeoapifyFeature)
GEOAPIFY_RESULT = TypeAdapter(GeoapifyResult)
APIFY_PLACE = TypeAdapter(ApifyPlace)
APIFY_ITEMS = TypeAdapter(list[Any])
ENRICHMENT_INPUT = TypeAdapter(EnrichmentInput)


def hunter_data(value: Any) -> HunterData:
    if not isinstance(value, dict):
        return HunterData()
    return HUNTER_DATA.validate_python(value)


def tomba_data(value: Any) -> TombaData:
    if not isinstance(value, dict):
        return TombaData()
    return TOMBA_DATA.validate_python(value)


def parse_treg(value: Any) -> TregResponse:
    if not isinstance(value, dict):
        return TregResponse()
    return TREG.validate_python(value)


def parse_verifalia(value: Any) -> VerifaliaResponse:
    if not isinstance(value, dict):
        return VerifaliaResponse()
    return VERIFALIA.validate_python(value)


def parse_foursquare(value: Any) -> FoursquareSearchResponse:
    if not isinstance(value, dict):
        return FoursquareSearchResponse()
    return FOURSQUARE.validate_python(value)


def parse_geoapify(value: Any) -> GeoapifyResponse:
    if not isinstance(value, dict):
        return GeoapifyResponse()
    return GEOAPIFY.validate_python(value)


def parse_apify_items(value: Any) -> list[Any]:
    if not isinstance(value, list):
        return []
    return APIFY_ITEMS.validate_python(value)
