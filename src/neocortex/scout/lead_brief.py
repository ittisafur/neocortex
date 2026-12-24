"""Lead brief: facts, service rules, qualification, angles and pitch.

Pure helpers (`build_facts`, `suggest_services`, `passes_basic_rules`,
`brief_input_hash`) do no I/O. `generate_brief` and `generate_pitch` call
`chat_complete` with tasks `lead_brief`, `fact_check` and `pitch`.
"""

from __future__ import annotations

import difflib
import hashlib
import html
import json
import re
from typing import Any, Literal, TypedDict

from pydantic import Field

from neocortex.llm.complete import chat_complete
from neocortex.obs import error_text, log_event
from neocortex.schemas import TolerantModel
from neocortex.scout.lead_brief_prompts import (
    BANNED_PHRASES,
    EXAMPLE_ANGLE_TEXTS,
    SERVICE_LABELS,
    brief_system,
    brief_user,
    fact_check_system,
    fact_check_user,
    seller_facts,
    pitch_system,
    pitch_user,
    repair_user,
)
from neocortex.scout.pipeline_schemas import load_json_object, load_signals
from neocortex.scout.scoring import google_review_cap
from neocortex.scout.website_text import page_fact_id

BRIEF_MAX_TOKENS = 4000
_CHECK_TOKENS = 3500
_PITCH_TOKENS = 1200

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?")
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}\b)")
_PLACEHOLDER_RE = re.compile(r"\[[^\[\]]+\]")
_WORD_RE = re.compile(r"\S+")
_CLOSED_RE = re.compile(r"closed[_\s-]*permanently|permanently[_\s-]*closed", re.I)
_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```")
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")
_SINCE_RE = re.compile(r"\bsince\s+((?:19|20)\d{2})\b", re.I)
_YEARS_RE = re.compile(r"\b(\d{1,3})\+?\s+years?\b", re.I)
_FAMILY_RE = re.compile(
    r"\b(family[- ]owned|family[- ]operated|locally owned|owner[- ]operated|owner[- ]run)\b",
    re.I,
)
_FINANCE_RE = re.compile(r"\b(financing|finance available|we finance)\b", re.I)
_EMERGENCY_RE = re.compile(r"\b(emergency|24\s*/\s*7|24-hour|24 hour|after[- ]hours)\b", re.I)
_GUARANTEE_RE = re.compile(r"\b(guarantee[d]?|warranty)\b", re.I)
_HIRING_RE = re.compile(r"\b(now hiring|we're hiring|we are hiring|join our team|careers)\b", re.I)
_FRANCHISE_RE = re.compile(r"\b(franchise|national chain)\b", re.I)
_LOCATIONS_RE = re.compile(
    r"\b(our locations|two locations|three locations|multiple locations|second location|"
    r"\d+\s+locations)\b",
    re.I,
)
_SITE_REVIEWS_RE = re.compile(r"\b(\d[\d,]{1,6})\s+(?:google\s+)?reviews?\b", re.I)
_WHY_NOW_FILLER_RE = re.compile(
    r"no specific trigger|no urgent trigger|nothing in the facts|trigger is known|"
    r"no (?:clear |real )?reason to act now",
    re.I,
)
_GENERIC_TITLES = frozenset({"business phone", "website contact", "contact", "phone"})
_ABS_COST_RE = re.compile(
    r"\b(you are losing|you're losing|they are losing|is losing|lost \d|missed calls)\b",
    re.I,
)

_SERVICE_ALIASES: dict[str, tuple[str, ...]] = {
    "website": (
        "website",
        "web site",
        "web design",
        "webdev",
        "web development",
        "sitio web",
        "página web",
        "pagina web",
        "site web",
        "sito web",
        "webseite",
        "site internet",
        "web apps",
        "web app",
        "webapps",
    ),
    "seo": ("seo", "search engine", "posicionamiento", "référencement", "referencement"),
    "google_profile": (
        "google profile",
        "google business",
        "gbp",
        "google maps",
        "ficha de google",
        "fiche google",
    ),
    "reviews": ("review", "reviews", "reputation", "reseñas", "avis", "recensioni"),
    "booking": (
        "booking",
        "online booking",
        "appointment",
        "scheduling",
        "reservas",
        "réservation",
        "prenotazioni",
    ),
    "lead_capture": (
        "lead capture",
        "contact form",
        "enquiry",
        "inquiry",
        "captura de leads",
        "prise de contact",
    ),
    "chatbot": (
        "chatbot",
        "chat bot",
        "live chat",
        "chat en vivo",
        "rag",
        "knowledge system",
        "knowledge systems",
    ),
    "automation": ("automation", "automat", "follow-up", "follow up", "zapier", "ai agents"),
    "crm": ("crm", "pipeline", "customer relationship"),
    "voice_agent": (
        "voice ai",
        "voice agent",
        "ai phone",
        "phone agent",
        "ai agents",
        "voice",
    ),
}

_US_STATES = {
    "alabama": "al",
    "alaska": "ak",
    "arizona": "az",
    "arkansas": "ar",
    "california": "ca",
    "colorado": "co",
    "connecticut": "ct",
    "delaware": "de",
    "florida": "fl",
    "georgia": "ga",
    "hawaii": "hi",
    "idaho": "id",
    "illinois": "il",
    "indiana": "in",
    "iowa": "ia",
    "kansas": "ks",
    "kentucky": "ky",
    "louisiana": "la",
    "maine": "me",
    "maryland": "md",
    "massachusetts": "ma",
    "michigan": "mi",
    "minnesota": "mn",
    "mississippi": "ms",
    "missouri": "mo",
    "montana": "mt",
    "nebraska": "ne",
    "nevada": "nv",
    "new hampshire": "nh",
    "new jersey": "nj",
    "new mexico": "nm",
    "new york": "ny",
    "north carolina": "nc",
    "north dakota": "nd",
    "ohio": "oh",
    "oklahoma": "ok",
    "oregon": "or",
    "pennsylvania": "pa",
    "rhode island": "ri",
    "south carolina": "sc",
    "south dakota": "sd",
    "tennessee": "tn",
    "texas": "tx",
    "utah": "ut",
    "vermont": "vt",
    "virginia": "va",
    "washington": "wa",
    "west virginia": "wv",
    "wisconsin": "wi",
    "wyoming": "wy",
}
_VAGUE_PLACES = frozenset(
    {
        "the area",
        "area",
        "the service area",
        "service area",
        "our area",
        "the region",
        "region",
        "the territory",
    }
)

_CHECK_KEYS = ("fit", "need", "ability_to_pay", "reachable", "timing")
_RATINGS = frozenset({"good", "mixed", "poor", "unknown"})
_VERDICTS = frozenset({"strong", "possible", "skip"})


class Fact(TypedDict):
    label: str
    value: str
    source: str


class BriefLlmOutput(TolerantModel):
    verdict: str = "possible"
    verdict_score: float = 0
    headline: str = ""
    analysis: dict[str, Any] | None = None
    qualification: dict[str, Any] | None = None
    services: list[Any] | None = None
    angles: list[Any] | None = None


class PitchLlmOutput(TolerantModel):
    call_opener: str = ""
    email_subject: str = ""
    email_body: str = ""
    follow_up: str = ""
    objections: list[Any] | None = None
    next_step: str = ""


class ClaimSchema(TolerantModel):
    text: str = ""
    evidence: list[str] = Field(default_factory=list)


class CheckSchema(TolerantModel):
    rating: str = "unknown"
    reason: str = ""
    evidence: list[str] = Field(default_factory=list)


class FirstJobSchema(TolerantModel):
    offer: str = ""
    why: str = ""
    then: str = ""
    evidence: list[str] = Field(default_factory=list)


class AnalysisSchema(TolerantModel):
    what_they_do: ClaimSchema = Field(default_factory=ClaimSchema)
    who_they_serve: ClaimSchema = Field(default_factory=ClaimSchema)
    how_customers_reach_them: ClaimSchema = Field(default_factory=ClaimSchema)
    working: list[ClaimSchema] = Field(default_factory=list)
    missing: list[ClaimSchema] = Field(default_factory=list)
    unknown: list[str] = Field(default_factory=list)
    first_job: FirstJobSchema = Field(default_factory=FirstJobSchema)


class QualificationSchema(TolerantModel):
    fit: CheckSchema = Field(default_factory=CheckSchema)
    need: CheckSchema = Field(default_factory=CheckSchema)
    ability_to_pay: CheckSchema = Field(default_factory=CheckSchema)
    reachable: CheckSchema = Field(default_factory=CheckSchema)
    timing: CheckSchema = Field(default_factory=CheckSchema)
    blockers: list[ClaimSchema] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class ServiceSchema(TolerantModel):
    key: str = ""
    label: str = ""
    reason: str = ""
    evidence: list[str] = Field(default_factory=list)
    confidence: float = 0
    offered: bool = False
    profile_service: str = ""


class AngleSchema(TolerantModel):
    id: str = ""
    title: str = ""
    hook: str = ""
    cost: str = ""
    why_now: str = ""
    service_key: str = ""
    evidence: list[str] = Field(default_factory=list)
    avoid: str = ""


class BriefSchemaOutput(TolerantModel):
    verdict: str = "possible"
    verdict_score: float = 0
    headline: str = ""
    analysis: AnalysisSchema = Field(default_factory=AnalysisSchema)
    qualification: QualificationSchema = Field(default_factory=QualificationSchema)
    services: list[ServiceSchema] = Field(default_factory=list)
    angles: list[AngleSchema] = Field(default_factory=list)


class ObjectionSchema(TolerantModel):
    objection: str = ""
    answer: str = ""


class PitchSchemaOutput(TolerantModel):
    call_opener: str = ""
    email_subject: str = ""
    email_body: str = ""
    follow_up: str = ""
    objections: list[ObjectionSchema] = Field(default_factory=list)
    next_step: str = ""


class FactCheckClaimSchema(TolerantModel):
    """`why` comes before `verdict` so the model reasons before it decides."""

    id: str = ""
    why: str = ""
    verdict: Literal["ok", "opinion", "wrong"] = "wrong"


class FactCheckSchemaOutput(TolerantModel):
    claims: list[FactCheckClaimSchema] = Field(default_factory=list)


_UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "title",
        "default",
        "examples",
        "$schema",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "pattern",
        "format",
        "minProperties",
        "maxProperties",
        "patternProperties",
        "unevaluatedProperties",
    }
)
_NAMED_SCHEMA_MAPS = frozenset({"properties", "$defs", "definitions"})


def _strictify_schema(node: Any) -> Any:
    if isinstance(node, list):
        return [_strictify_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _NAMED_SCHEMA_MAPS and isinstance(value, dict):
            # Keep property and definition names even when they match schema keywords.
            out[key] = {name: _strictify_schema(child) for name, child in value.items()}
            continue
        if key in _UNSUPPORTED_SCHEMA_KEYS:
            continue
        out[key] = _strictify_schema(value)
    if "properties" in out or out.get("type") == "object":
        props = out.get("properties") if isinstance(out.get("properties"), dict) else {}
        out["type"] = "object"
        out["properties"] = props
        out["required"] = list(props)
        out["additionalProperties"] = False
    return out


def strict_json_schema(model: type[TolerantModel]) -> dict[str, Any]:
    """Strict structured-output schema: every property required, no extras."""
    return _strictify_schema(model.model_json_schema())


# One schema per task, kept next to the Pydantic output models.
BRIEF_JSON_SCHEMA = strict_json_schema(BriefSchemaOutput)
PITCH_JSON_SCHEMA = strict_json_schema(PitchSchemaOutput)
FACT_CHECK_JSON_SCHEMA = strict_json_schema(FactCheckSchemaOutput)

_TASK_JSON_SCHEMAS = {
    "lead_brief": BRIEF_JSON_SCHEMA,
    "pitch": PITCH_JSON_SCHEMA,
    "fact_check": FACT_CHECK_JSON_SCHEMA,
}


def _s(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _int(value: Any) -> int | None:
    if value is None or value is False:
        return None
    if isinstance(value, bool):
        return int(value)
    try:
        if isinstance(value, str) and not value.strip():
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    if value is None or value is False or value is True:
        return None
    try:
        if isinstance(value, str) and not value.strip():
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fact(label: str, value: str, source: str) -> Fact:
    return {"label": label, "value": value, "source": source}


def _research_signals(research: dict[str, Any] | None) -> dict[str, Any]:
    if not research:
        return {}
    raw = research.get("signals_json")
    if isinstance(raw, dict):
        signals = dict(raw)
    elif isinstance(raw, str) and raw:
        signals = load_signals(raw)
    elif isinstance(research.get("signals"), dict):
        signals = dict(research["signals"])
    else:
        signals = {}
    for key in (
        "has_contact_form",
        "has_booking",
        "has_chat",
        "has_online_payment",
        "has_analytics",
        "has_social_links",
        "has_phone_cta",
        "has_email_cta",
        "has_google_profile",
        "has_viewport_meta",
        "website_title",
        "ssl_enabled",
        "meta_description",
        "headings",
        "page_text",
    ):
        if key not in signals and key in research:
            signals[key] = research.get(key)
    if "website_title" not in signals and research.get("website_title"):
        signals["website_title"] = research.get("website_title")
    return signals


def _site_read(business: dict[str, Any], research: dict[str, Any] | None) -> str:
    """`read`, `unread`, or `none`."""
    if not _s(business.get("website_url")):
        return "none"
    if not research:
        return "unread"
    status = _s(research.get("research_status")).lower()
    if status in {"failed", "error"}:
        return "unread"
    website_status = _s(research.get("website_status")).lower()
    if website_status in {"error", "failed"}:
        return "unread"
    if status in {"", "pending"} and not research.get("signals_json") and not research.get(
        "has_booking"
    ) and not research.get("website_title"):
        return "unread"
    if status == "completed" or research.get("signals_json") or research.get("website_title"):
        return "read"
    if status:
        return "unread"
    return "read" if research else "unread"


def _primary_contact(contacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    rows = [c for c in contacts if isinstance(c, dict)]
    if not rows:
        return None
    for row in rows:
        if _truthy(row.get("is_primary")):
            return row
    return rows[0]


def _has_email(business: dict[str, Any], research: dict[str, Any] | None, contacts: list[dict]) -> bool:
    del business
    for row in contacts:
        if isinstance(row, dict) and _s(row.get("email")):
            return True
    signals = _research_signals(research)
    hits = signals.get("contact_hits") or []
    if isinstance(hits, list):
        for hit in hits:
            if isinstance(hit, dict) and _s(hit.get("kind")).lower() == "email" and _s(hit.get("value")):
                return True
    return False


def _has_phone(business: dict[str, Any], contacts: list[dict]) -> bool:
    if _s(business.get("phone")):
        return True
    for row in contacts:
        if isinstance(row, dict) and _s(row.get("phone")):
            return True
    return False


def _signal_phrase(detected: bool, seen: str, unseen: str) -> str:
    return seen if detected else unseen


def _plain(value: Any) -> str:
    text = html.unescape(_s(value))
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _page_text_map(signals: dict[str, Any]) -> dict[str, str]:
    raw = signals.get("page_text")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for path, text in raw.items():
        cleaned = _plain(text)
        cleaned = _EMAIL_RE.sub(" ", cleaned)
        cleaned = _PHONE_RE.sub(
            lambda m: m.group(0) if len(re.sub(r"\D", "", m.group(0))) < 7 else " ",
            cleaned,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            out[str(path)] = cleaned
    return out


def _site_blob(facts: dict[str, Fact], extra: str = "") -> str:
    parts = [
        extra,
        _fact_value(facts, "listing.name"),
        _fact_value(facts, "listing.description"),
        _fact_value(facts, "site.title"),
        _fact_value(facts, "site.meta"),
        _fact_value(facts, "site.headings"),
    ]
    for fid, row in facts.items():
        if fid.startswith("page."):
            parts.append(_s(row.get("value")))
    return " ".join(p for p in parts if p)


def _first_match(pattern: re.Pattern[str], blob: str) -> str:
    match = pattern.search(blob or "")
    return match.group(0).strip() if match else ""


def _years_phrase(blob: str) -> str:
    since = _SINCE_RE.search(blob or "")
    if since:
        return f"since {since.group(1)}"
    years = _YEARS_RE.search(blob or "")
    if years:
        return f"{years.group(1)} years"
    return ""


def _add_page_facts(facts: dict[str, Fact], pages: dict[str, str]) -> None:
    used: set[str] = set()
    ordered = sorted(pages.items(), key=lambda item: (0 if page_fact_id(item[0]) == "page.home" else 1 if page_fact_id(item[0]) == "page.about" else 2, item[0]))
    for path, text in ordered:
        fid = page_fact_id(path)
        if fid in used:
            fid = f"{fid}.{len(used)}"
        used.add(fid)
        label = "Home page text" if fid == "page.home" else "About page text" if fid == "page.about" else f"Page text ({path})"
        facts[fid] = _fact(label, text, "research")


def _add_promise_facts(facts: dict[str, Fact], blob: str) -> None:
    years = _years_phrase(blob)
    if years:
        facts["unknown.years"] = _fact("Years in business", years, "research")
        facts["site.years"] = _fact("Years named on the site", years, "research")
    family = _first_match(_FAMILY_RE, blob)
    if family:
        facts["site.family"] = _fact("Owner-run or family wording", family, "research")
    finance = _first_match(_FINANCE_RE, blob)
    if finance:
        facts["site.financing"] = _fact("Financing named on the site", finance, "research")
    emergency = _first_match(_EMERGENCY_RE, blob)
    if emergency:
        facts["site.emergency"] = _fact("Emergency or 24-hour wording", emergency, "research")
    guarantee = _first_match(_GUARANTEE_RE, blob)
    if guarantee:
        facts["site.guarantee"] = _fact("Guarantee or warranty wording", guarantee, "research")
    hiring = _first_match(_HIRING_RE, blob)
    if hiring:
        facts["site.hiring"] = _fact("Hiring wording", hiring, "research")
    locations = _first_match(_LOCATIONS_RE, blob)
    if locations:
        facts["unknown.locations"] = _fact("Number of locations", locations, "research")
        facts["site.locations"] = _fact("Locations named on the site", locations, "research")
    quoted = _SITE_REVIEWS_RE.search(blob or "")
    if quoted:
        facts["site.reviews_quoted"] = _fact(
            "Review count quoted on the site",
            quoted.group(1).replace(",", ""),
            "research",
        )
    if _FRANCHISE_RE.search(blob or ""):
        facts["site.franchise"] = _fact("Franchise wording", "franchise", "research")


def build_facts(
    business: dict,
    research: dict | None,
    contacts: list[dict],
    enrichment: dict | None,
) -> dict[str, Fact]:
    """Turn listing, research, contacts and enrichment into labelled facts."""
    business = business or {}
    contacts = contacts or []
    facts: dict[str, Fact] = {}

    name = _s(business.get("name")) or "unknown"
    facts["listing.name"] = _fact("Business name", name, "listing")
    industry = _s(business.get("industry"))
    facts["listing.industry"] = _fact(
        "Industry on listing",
        industry or "unknown",
        "listing",
    )
    city = _s(business.get("city"))
    state = _s(business.get("state"))
    country = _s(business.get("country"))
    place = ", ".join(p for p in (city, state, country) if p) or "unknown"
    facts["listing.location"] = _fact("Location", place, "listing")
    facts["listing.website"] = _fact(
        "Website URL on listing",
        _s(business.get("website_url")) or "none on listing",
        "listing",
    )
    facts["listing.phone_present"] = _fact(
        "Phone on listing",
        "yes" if _s(business.get("phone")) else "no",
        "listing",
    )

    reviews = _int(business.get("review_count"))
    if reviews is None or reviews <= 0:
        facts["listing.reviews"] = _fact("Google review count", "unknown", "listing")
    else:
        facts["listing.reviews"] = _fact("Google review count", str(reviews), "listing")

    rating = _float(business.get("rating"))
    if rating is None or rating <= 0:
        facts["listing.rating"] = _fact("Google rating", "unknown", "listing")
    else:
        facts["listing.rating"] = _fact("Google rating", str(rating), "listing")

    photos = _int(business.get("photo_count"))
    if photos is None or photos <= 0:
        facts["listing.photos"] = _fact("Google photo count", "unknown", "listing")
    else:
        facts["listing.photos"] = _fact("Google photo count", str(photos), "listing")

    employees = _int(business.get("employee_count"))
    if employees is None or employees <= 0:
        facts["listing.staff"] = _fact("Staff count", "unknown", "listing")
    else:
        facts["listing.staff"] = _fact("Staff count", str(employees), "listing")

    status = _s(business.get("business_status")) or "unknown"
    facts["listing.status"] = _fact("Business status", status, "listing")
    claim = _s(business.get("gbp_claim_status")) or "unknown"
    facts["listing.gbp_claim"] = _fact("Google profile claim status", claim, "listing")
    description = _plain(business.get("description"))
    if description:
        facts["listing.description"] = _fact("Listing description", description[:240], "listing")

    site = _site_read(business, research)
    if site == "none":
        facts["site.read"] = _fact("Website read", "no website on listing", "listing")
    elif site == "unread":
        reason = _plain((research or {}).get("research_summary")) or "site could not be read"
        facts["site.read"] = _fact("Website read", f"unread: {reason[:160]}", "research")
    else:
        facts["site.read"] = _fact("Website read", "yes", "research")
        signals = _research_signals(research)
        title = _plain(signals.get("website_title") or (research or {}).get("website_title"))
        facts["site.title"] = _fact("Website title", title or "unknown", "research")
        meta = _plain(signals.get("meta_description"))
        if meta:
            facts["site.meta"] = _fact("Meta description", meta[:500], "research")
        ssl = (research or {}).get("ssl_enabled")
        if ssl is None:
            ssl = signals.get("ssl_enabled")
        if ssl is None or ssl == "":
            facts["site.ssl"] = _fact("HTTPS", "unknown", "research")
        else:
            facts["site.ssl"] = _fact("HTTPS", "yes" if _truthy(ssl) else "I didn't see HTTPS", "research")

        def _sig(fid: str, label: str, key: str, seen: str, unseen: str) -> None:
            detected = _truthy(signals.get(key) if key in signals else (research or {}).get(key))
            facts[fid] = _fact(label, _signal_phrase(detected, seen, unseen), "research")

        _sig(
            "site.booking",
            "Online booking",
            "has_booking",
            "The site appears to offer online booking; confirm it is not only a request form",
            "I didn't see a way to book online",
        )
        _sig(
            "site.form",
            "Form on the site",
            "has_contact_form",
            "The site has a form; any form counts, including search or login",
            "I didn't see a form",
        )
        _sig(
            "site.chat",
            "Chat widget",
            "has_chat",
            "The site has a chat widget; this can be a false match",
            "I didn't see a chat widget",
        )
        _sig(
            "site.phone_cta",
            "Call prompt",
            "has_phone_cta",
            "The site asks people to call; this does not show missed calls",
            "I didn't see a prompt to call",
        )
        _sig(
            "site.email_cta",
            "Email link",
            "has_email_cta",
            "The site has an email link",
            "I didn't see an email link",
        )
        _sig(
            "site.viewport",
            "Phone layout tag",
            "has_viewport_meta",
            "The site has a mobile layout tag; this does not prove it works well on a phone",
            "I didn't see a mobile layout tag",
        )
        _sig(
            "site.analytics",
            "Analytics script",
            "has_analytics",
            "The site has an analytics script; this is not proof they run ads",
            "I didn't see an analytics script",
        )
        _sig(
            "site.google_link",
            "Maps or Google profile link on site",
            "has_google_profile",
            "The site has a maps or Google profile link; this does not prove the profile is claimed",
            "I didn't see a maps or Google profile link",
        )
        _sig(
            "site.payment",
            "Online payment",
            "has_online_payment",
            "The site appears to take payment online; script names can be a false match",
            "I didn't see a way to pay online",
        )
        headings = signals.get("headings") or []
        if isinstance(headings, list) and headings:
            clean = [_plain(h) for h in headings if _plain(h)]
            if clean:
                facts["site.headings"] = _fact("Page headings", "; ".join(clean), "research")
        tech = signals.get("technology") or (research or {}).get("website_technology")
        if isinstance(tech, list) and tech:
            facts["site.technology"] = _fact(
                "Website technology", ", ".join(str(t) for t in tech if t), "research"
            )
        elif _s(tech):
            facts["site.technology"] = _fact("Website technology", _plain(tech), "research")
        _add_page_facts(facts, _page_text_map(signals))
        _add_promise_facts(facts, _site_blob(facts))

    if site != "read":
        _add_promise_facts(facts, _site_blob(facts, description))

    primary = _primary_contact(contacts)
    first = _s((primary or {}).get("first_name"))
    if not first:
        full = _s((primary or {}).get("full_name"))
        first = full.split()[0] if full else ""
    facts["contact.first_name"] = _fact(
        "Owner or contact first name",
        first or "unknown",
        "contacts",
    )
    facts["contact.title"] = _fact(
        "Contact title",
        _s((primary or {}).get("title")) or "unknown",
        "contacts",
    )
    facts["contact.has_email"] = _fact(
        "Email address on file",
        "yes" if _has_email(business, research, contacts) else "no",
        "contacts",
    )
    facts["contact.has_phone"] = _fact(
        "Phone number on file",
        "yes" if _has_phone(business, contacts) else "no",
        "contacts",
    )
    facts["contact.count"] = _fact("Contacts stored", str(len(contacts)), "contacts")

    if enrichment:
        facts["enrichment.status"] = _fact(
            "Enrichment status",
            _s(enrichment.get("enrich_status")) or "unknown",
            "enrichment",
        )
        found = _int(enrichment.get("contacts_found"))
        facts["enrichment.contacts_found"] = _fact(
            "Contacts found in enrichment",
            str(found) if found is not None else "unknown",
            "enrichment",
        )
    else:
        facts["enrichment.status"] = _fact("Enrichment status", "unknown", "enrichment")

    if "unknown.years" not in facts:
        facts["unknown.years"] = _fact("Years in business", "unknown", "unknown")
    if "unknown.locations" not in facts:
        facts["unknown.locations"] = _fact("Number of locations", "unknown", "unknown")
    facts["unknown.ads"] = _fact("Paid ads", "unknown", "unknown")
    return facts


def _profile_services(profile: dict | None) -> list[str]:
    if not profile:
        return []
    raw = profile.get("services") or []
    names: list[str] = []
    if isinstance(raw, str) and raw.strip():
        names.append(raw.strip())
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                names.append(item.strip())
            elif isinstance(item, dict):
                name = _s(item.get("name") or item.get("title") or item.get("label") or item.get("service"))
                if name:
                    names.append(name)
    if names:
        return names
    description = _s(profile.get("description"))
    return [description] if description else []


def _match_profile_service(key: str, offered: list[str]) -> str:
    aliases = _SERVICE_ALIASES.get(key, ())
    label = SERVICE_LABELS.get(key, key).lower()
    for name in offered:
        low = name.lower()
        if label in low or key.replace("_", " ") in low:
            return name
        if any(alias in low for alias in aliases):
            return name
    return ""


def _fact_value(facts: dict[str, Fact], fid: str) -> str:
    row = facts.get(fid) or {}
    return _s(row.get("value"))


def _unseen(facts: dict[str, Fact], fid: str) -> bool:
    return _fact_value(facts, fid).lower().startswith("i didn't see")


def _phone_shown(facts: dict[str, Fact]) -> bool:
    return (
        _fact_value(facts, "listing.phone_present") == "yes"
        or _fact_value(facts, "contact.has_phone") == "yes"
        or (
            "site.phone_cta" in facts
            and not _unseen(facts, "site.phone_cta")
        )
    )


def suggest_services(facts: dict, profile: dict | None) -> list[dict]:
    """Evidence-backed service candidates, offered services ranked first."""
    offered_names = _profile_services(profile)
    site_read = _fact_value(facts, "site.read")
    candidates: list[dict[str, Any]] = []

    def add(key: str, reason: str, evidence: list[str], confidence: float) -> None:
        evidence = [fid for fid in evidence if fid in facts]
        if not evidence:
            return
        matched = _match_profile_service(key, offered_names)
        candidates.append(
            {
                "key": key,
                "label": SERVICE_LABELS[key],
                "reason": reason,
                "evidence": evidence,
                "confidence": max(0.0, min(1.0, confidence)),
                "offered": bool(matched),
                "profile_service": matched,
            }
        )

    website = _fact_value(facts, "listing.website")
    if website == "none on listing":
        add(
            "website",
            "The listing has no website URL.",
            ["listing.website"],
            0.86,
        )
    elif site_read == "yes" and _unseen(facts, "site.viewport"):
        add(
            "website",
            "I didn't see a sign the site is set up for phones.",
            ["site.viewport", "site.read"],
            0.62,
        )

    if site_read == "yes":
        title = _fact_value(facts, "site.title")
        if title in {"", "unknown"}:
            add("seo", "I didn't see a website title.", ["site.title"], 0.58)
        if _unseen(facts, "site.booking"):
            add(
                "booking",
                "I didn't see a way to book online.",
                ["site.booking"],
                0.8,
            )
        if _unseen(facts, "site.form") and _unseen(facts, "site.booking"):
            add(
                "lead_capture",
                "I didn't see a form or a way to book online.",
                ["site.form", "site.booking"],
                0.74,
            )
        elif _unseen(facts, "site.form"):
            add(
                "lead_capture",
                "I didn't see a form a visitor could use to leave a request.",
                ["site.form"],
                0.66,
            )
        chat_extra = []
        if _unseen(facts, "site.booking"):
            chat_extra.append("site.booking")
        if _unseen(facts, "site.form"):
            chat_extra.append("site.form")
        if "site.emergency" in facts:
            chat_extra.append("site.emergency")
        if _unseen(facts, "site.chat") and chat_extra:
            add(
                "chatbot",
                "I didn't see a chat widget, and a visitor also has a thin way to leave a request.",
                ["site.chat", *chat_extra],
                0.42,
            )
        if _unseen(facts, "site.booking") or _unseen(facts, "site.form"):
            add(
                "automation",
                "A visitor still has to call or wait for someone to pick up a request.",
                [fid for fid in ("site.booking", "site.form") if fid in facts],
                0.5,
            )

    phone_first = _phone_shown(facts) and (
        (site_read == "yes" and _unseen(facts, "site.booking"))
        or "site.emergency" in facts
        or site_read.startswith("unread")
    )
    if phone_first:
        evidence = [fid for fid in ("listing.phone_present", "site.phone_cta", "site.booking", "site.emergency", "site.read") if fid in facts]
        add(
            "voice_agent",
            "The shop is reached by phone, and I didn't see a way to book online."
            if site_read == "yes" and _unseen(facts, "site.booking")
            else "The shop is reached by phone.",
            evidence,
            0.7,
        )

    claim = _fact_value(facts, "listing.gbp_claim").lower()
    photos = _fact_value(facts, "listing.photos")
    reviews = _fact_value(facts, "listing.reviews")
    if claim == "unclaimed":
        add(
            "google_profile",
            "The Google profile is marked unclaimed.",
            ["listing.gbp_claim"],
            0.84,
        )
    elif photos.isdigit() and reviews.isdigit() and int(reviews) >= 50 and int(photos) <= 5:
        add(
            "google_profile",
            f"The listing shows {reviews} reviews and {photos} photos.",
            ["listing.photos", "listing.reviews"],
            0.72,
        )
    elif photos == "unknown" or (photos.isdigit() and int(photos) < 3):
        add(
            "google_profile",
            "The listing photo count is unknown or low.",
            ["listing.photos", "listing.gbp_claim"],
            0.52,
        )

    rating = _fact_value(facts, "listing.rating")
    try:
        rating_n = float(rating)
    except ValueError:
        rating_n = 0.0
    if 0 < rating_n < 4.0:
        add(
            "reviews",
            f"The Google rating on the listing is {rating}.",
            ["listing.rating"],
            0.7,
        )
    elif reviews == "unknown":
        add(
            "reviews",
            "The Google review count is unknown.",
            ["listing.reviews"],
            0.4,
        )

    staff = _fact_value(facts, "listing.staff")
    contact_count = _int(_fact_value(facts, "contact.count")) or 0
    if (staff.isdigit() and int(staff) >= 5) or contact_count >= 3:
        evidence = ["listing.staff"] if staff.isdigit() else ["contact.count"]
        add("crm", "More than one person appears to handle the work.", evidence, 0.48)

    # Offered first, then confidence, then key for stability.
    candidates.sort(key=lambda row: (not row["offered"], -float(row["confidence"]), row["key"]))
    # Deduplicate by key, keep first (best).
    seen: set[str] = set()
    unique: list[dict] = []
    for row in candidates:
        if row["key"] in seen:
            continue
        seen.add(row["key"])
        unique.append(row)
    return unique


def passes_basic_rules(business: dict, facts: dict, contacts: list[dict]) -> tuple[bool, str]:
    """Hard skips a founder would make before spending time on a brief.

    Size is not one of them: a shop with few reviews can start with a small job.
    """
    business = business or {}
    facts = facts or {}
    contacts = contacts or []

    status = _s(business.get("business_status")) or _fact_value(facts, "listing.status")
    if _CLOSED_RE.search(status or ""):
        return False, "Business is permanently closed"

    has_phone = _has_phone(business, contacts) or _fact_value(facts, "listing.phone_present") == "yes" or _fact_value(
        facts, "contact.has_phone"
    ) == "yes"
    has_email = _fact_value(facts, "contact.has_email") == "yes" or any(
        isinstance(c, dict) and _s(c.get("email")) for c in contacts
    )
    has_website = bool(_s(business.get("website_url"))) or (
        _fact_value(facts, "listing.website") not in {"", "none on listing"}
    )
    if not (has_phone or has_email or has_website):
        return False, "No phone, email or website on file"
    return True, ""


def _canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _canonical(value[k]) for k in sorted(value, key=lambda x: str(x))}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


# Bump when the brief prompt or the facts the model sees change.
BRIEF_PROMPT_VERSION = "6"

_SELLER_HASH_KEYS = (
    "name",
    "kind",
    "description",
    "services",
    "pricing",
    "prohibited_claims",
    "benefits",
    "sales_tone",
)
_ICP_HASH_KEYS = (
    "target_industries",
    "geographies",
    "company_size_signals",
    "disqualifiers",
    "pain_hypotheses",
    "qualification_questions",
)


def _seller_fields_for_hash(profile: dict | None) -> dict[str, Any]:
    if not profile:
        return {}
    return {key: profile.get(key) for key in _SELLER_HASH_KEYS if key in profile}


def _icp_fields_for_hash(icp: dict | None) -> dict[str, Any]:
    if not icp:
        return {}
    inner = icp.get("icp") if isinstance(icp.get("icp"), dict) else icp
    if not isinstance(inner, dict):
        return {}
    return {key: inner[key] for key in _ICP_HASH_KEYS if inner.get(key)}


def brief_input_hash(
    business: dict | None = None,
    research: dict | None = None,
    contacts: list[dict] | None = None,
    enrichment: dict | None = None,
    profile: dict | None = None,
    icp: dict | None = None,
    **kwargs: Any,
) -> str:
    """Stable hash of brief inputs. Unchanged input means no new model call unless forced."""
    business = kwargs.get("business", business) or {}
    research = kwargs.get("research", research)
    contacts = kwargs.get("contacts", contacts) or []
    enrichment = kwargs.get("enrichment", enrichment)
    profile = kwargs.get("profile", profile)
    icp = kwargs.get("icp", icp)
    facts = build_facts(business, research, contacts, enrichment)
    payload = {
        "prompt_version": BRIEF_PROMPT_VERSION,
        "facts": _canonical(_facts_for_model(facts)),
        "suggested_services": _canonical(suggest_services(facts, profile)),
        "profile": _canonical(_seller_fields_for_hash(profile)),
        "icp": _canonical(_icp_fields_for_hash(icp)),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _norm_num(token: str) -> str:
    try:
        value = float(token)
    except ValueError:
        return token
    return str(int(value)) if value == int(value) else str(value)


def _numbers_in(text: str) -> set[str]:
    scan = _THOUSANDS_RE.sub("", text or "")
    return {_norm_num(m.group(0)) for m in _NUMBER_RE.finditer(scan)}


def _cited_numbers(facts: dict[str, Fact], evidence: list[str]) -> set[str]:
    allowed: set[str] = set()
    for fid in evidence:
        row = facts.get(fid) or {}
        allowed |= _numbers_in(_s(row.get("label")))
        allowed |= _numbers_in(_s(row.get("value")))
        allowed |= _numbers_in(fid)
    return allowed


def _clean_evidence(raw: Any, facts: dict[str, Fact]) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        fid = _s(item)
        if fid in facts and fid not in out:
            out.append(fid)
    return out


def _text_supported(text: str, evidence: list[str], facts: dict[str, Fact]) -> bool:
    if not _s(text) or not evidence:
        return False
    cited = _cited_numbers(facts, evidence)
    for num in _numbers_in(text):
        if num not in cited:
            return False
    return True


_PLAIN_SUBS = (
    (re.compile(r"on the pages that were read", re.I), ""),
    (re.compile(r"listing phone is on file", re.I), "a phone is listed"),
    (re.compile(r"form tags?", re.I), "form"),
    (re.compile(r"viewport(?: meta tag)?", re.I), "mobile layout tag"),
    (re.compile(r"missed opportunities", re.I), "lost work"),
    (re.compile(r"\bleverage\b", re.I), "use"),
    (re.compile(r"\bstreamline\b", re.I), "simplify"),
    (re.compile(r"\benhance\b", re.I), "improve"),
    (re.compile(r"\bdetected\b", re.I), "seen"),
    (re.compile(r"\bsignals?\b", re.I), ""),
)


def plain_language(text: str) -> str:
    """Rewrite crawler phrasing in text the owner or seller will read."""
    out = text or ""
    for pattern, repl in _PLAIN_SUBS:
        out = pattern.sub(repl, out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    return out.strip(" ,;")


def _banned_left(text: str) -> bool:
    low = (text or "").lower()
    return any(phrase in low for phrase in BANNED_PHRASES)


_INFERRED_PROCESS_RE = re.compile(
    r"relies on|rely on|manual scheduling|manual booking|manually schedule",
    re.I,
)
_EXAMPLE_NORM_RE = re.compile(r"[^a-z0-9\s]")


def didnt_see_rule(text: str) -> str:
    """Absent signals are 'I didn't see', never 'they lack'."""
    out = plain_language(text)
    out = re.sub(r"\b(?:they lack|lacks|lack)\b", "I didn't see", out, flags=re.I)
    return out.strip()


def _facts_blob(facts: dict[str, Fact]) -> str:
    parts = []
    for row in facts.values():
        parts.append(_s(row.get("label")))
        parts.append(_s(row.get("value")))
    return " ".join(parts).lower()


def inferred_without_facts(text: str, facts: dict[str, Fact]) -> bool:
    """True when text claims a process the facts never named."""
    blob = _facts_blob(facts)
    for match in _INFERRED_PROCESS_RE.finditer(text or ""):
        if match.group(0).lower() not in blob:
            return True
    return False


def _norm_example_text(text: str) -> str:
    cleaned = _EXAMPLE_NORM_RE.sub(" ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


_EXAMPLE_ANGLE_SAMPLES = tuple(
    sample
    for sample in (_norm_example_text(text) for text in EXAMPLE_ANGLE_TEXTS)
    if sample
)


def _near_duplicate_span(left: str, right: str) -> bool:
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    if len(shorter) < 40 or shorter not in longer:
        return False
    return (len(shorter) / len(longer)) >= 0.85


def copies_example_text(text: str) -> bool:
    """True when hook or cost is nearly the same as a prompt example."""
    needle = _norm_example_text(text)
    if len(needle) < 18:
        return False
    for sample in _EXAMPLE_ANGLE_SAMPLES:
        if needle == sample:
            return True
        if difflib.SequenceMatcher(None, needle, sample).ratio() >= 0.86:
            return True
        if _near_duplicate_span(needle, sample):
            return True
    return False


def _headline_evidence(headline: str, facts: dict[str, Fact]) -> list[str]:
    low = (headline or "").lower()
    evidence: list[str] = []
    for fid, row in facts.items():
        value = _s(row.get("value"))
        if value and value.lower() not in {"unknown", "yes", "no"} and value.lower() in low:
            evidence.append(fid)
    if evidence:
        return evidence
    return [
        fid
        for fid in ("listing.name", "listing.reviews", "site.booking", "listing.website")
        if fid in facts
    ]


def headline_from_facts(
    verdict: str,
    facts: dict[str, Fact],
    skip_reason: str,
) -> str:
    """Fallback headline built only from verified facts."""
    if verdict == "skip":
        reason = skip_reason or "I found no clear problem to open with."
        return _clip_words(plain_language(f"Not worth a call: {reason}"), 20)
    name = _fact_value(facts, "listing.name") or "This lead"
    parts = [name]
    reviews = _fact_value(facts, "listing.reviews")
    if reviews not in {"", "unknown"}:
        parts.append(f"{reviews} Google reviews")
    if _fact_value(facts, "listing.website") == "none on listing":
        parts.append("no website on the listing")
    elif "site.booking" in facts and _unseen(facts, "site.booking"):
        parts.append("I didn't see a way to book online")
    elif _fact_value(facts, "listing.phone_present") == "yes":
        parts.append("a phone is on the listing")
    return _clip_words("Worth a call: " + "; ".join(parts), 20)


def _claim(raw: Any, facts: dict[str, Fact]) -> dict[str, Any] | None:
    if isinstance(raw, str):
        return None
    if not isinstance(raw, dict):
        return None
    text = plain_language(_s(raw.get("text") or raw.get("reason") or raw.get("statement")))
    evidence = _clean_evidence(raw.get("evidence"), facts)
    if not _text_supported(text, evidence, facts):
        return None
    if _banned_left(text):
        return None
    return {"text": text, "evidence": evidence}


def _claims(raw: Any, facts: dict[str, Fact]) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        claim = _claim(item, facts)
        if claim:
            out.append(claim)
    return out


_NOT_CITED = "Not enough cited facts."


def _unknown_check() -> dict[str, Any]:
    return {"rating": "unknown", "reason": _NOT_CITED, "evidence": []}


def _check(raw: Any, facts: dict[str, Fact]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return _unknown_check()
    rating = _s(raw.get("rating")).lower()
    if rating not in _RATINGS:
        rating = "unknown"
    reason = didnt_see_rule(_s(raw.get("reason") or raw.get("text")))
    evidence = _clean_evidence(raw.get("evidence"), facts)
    if rating != "unknown":
        # One bad sentence costs that sentence, not the whole rating.
        reason = " ".join(
            sentence
            for sentence in re.split(r"(?<=[.!?])\s+", reason)
            if _text_supported(sentence, evidence, facts)
            and not _banned_left(sentence)
            and not inferred_without_facts(sentence, facts)
        )
        if not reason:
            return _unknown_check()
    elif inferred_without_facts(reason, facts):
        return _unknown_check()
    if rating == "unknown":
        return {"rating": "unknown", "reason": reason or "Unknown.", "evidence": evidence}
    return {"rating": rating, "reason": reason, "evidence": evidence}


def _clip_words(text: str, limit: int) -> str:
    """Shorten to `limit` words, ending at a natural pause when there is one."""
    words = _WORD_RE.findall(text or "")
    if len(words) <= limit:
        return " ".join(words)
    kept = words[:limit]
    for i in range(limit - 1, limit // 2, -1):
        if kept[i][-1] in ".,;":
            return " ".join(kept[: i + 1]).rstrip(",;")
    return " ".join(kept)


def _strip_placeholders(text: str) -> str:
    cleaned = _PLACEHOLDER_RE.sub("", text or "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def _scrub_secrets(text: str, contacts: list[dict]) -> str:
    out = text or ""
    for row in contacts:
        if not isinstance(row, dict):
            continue
        email = _s(row.get("email"))
        phone = _s(row.get("phone"))
        if email:
            out = out.replace(email, "")
        if phone:
            out = out.replace(phone, "")
    return out


def _site_was_read(facts: dict[str, Fact]) -> bool:
    return _fact_value(facts, "site.read").lower() == "yes"


_SITE_GAP_RE = re.compile(
    r"\b(booking|chat|chatbot|form|viewport|analytics|mailto|widget|seo|ssl|https)\b",
    re.I,
)


def _drop_unread_site_gaps(analysis: dict[str, Any], facts: dict[str, Fact]) -> dict[str, Any]:
    if _site_was_read(facts):
        # Still rewrite "lack" language: absent signals are not detected.
        cleaned = []
        for claim in analysis.get("missing") or []:
            text = _s(claim.get("text"))
            if re.search(r"\blacks?\b", text, re.I):
                text = re.sub(r"\blacks?\b", "I didn't see", text, flags=re.I)
                claim = {**claim, "text": text}
            cleaned.append(claim)
        analysis["missing"] = cleaned
        return analysis
    kept_missing = []
    unknown = list(analysis.get("unknown") or [])
    for claim in analysis.get("missing") or []:
        evidence = [str(fid) for fid in (claim.get("evidence") or [])]
        text = _s(claim.get("text"))
        site_cite = any(fid.startswith("site.") for fid in evidence)
        site_gap = bool(_SITE_GAP_RE.search(text))
        if site_cite or site_gap:
            note = text or "Website gap"
            if note not in unknown:
                unknown.append(f"{note} (unknown: site was not read)")
            continue
        kept_missing.append(claim)
    marker = "Website details are unknown because the site was not read."
    if _fact_value(facts, "site.read") == "no website on listing":
        marker = "On-site details are unknown because the listing has no website."
    if marker not in unknown:
        unknown.append(marker)
    analysis["missing"] = kept_missing
    analysis["unknown"] = unknown
    return analysis


def _icp_dict(icp: dict | None) -> dict[str, Any]:
    if not icp:
        return {}
    if isinstance(icp.get("icp"), dict):
        return dict(icp["icp"])
    if isinstance(icp.get("icp_json"), str):
        return load_json_object(icp["icp_json"])
    return dict(icp)


def _listing_matches_place(place: str, business: dict) -> bool:
    city = _s(business.get("city")).lower()
    state = _s(business.get("state")).lower()
    country = _s(business.get("country")).lower()
    location = ", ".join(p for p in (city, state, country) if p)
    if place in location or place in {city, state, country}:
        return True
    abbrev = _US_STATES.get(place)
    if abbrev and state == abbrev:
        return True
    if len(place) == 2 and state == place:
        return True
    return any(name == place and short == state for name, short in _US_STATES.items())


def _disqualifier_hit(icp: dict | None, facts: dict[str, Fact], business: dict) -> str:
    data = _icp_dict(icp)
    raw = data.get("disqualifiers") or []
    if not isinstance(raw, list):
        return ""
    blob = " ".join(
        [
            _fact_value(facts, "listing.name"),
            _fact_value(facts, "listing.industry"),
            _fact_value(facts, "listing.description"),
            _fact_value(facts, "site.title"),
            _fact_value(facts, "site.headings"),
            _s(business.get("name")),
        ]
    ).lower()
    booking = _fact_value(facts, "site.booking").lower()
    location = _fact_value(facts, "listing.location").lower()
    for item in raw:
        text = _s(item).lower()
        if not text:
            continue
        if "franchise" in text and "franchise" in blob:
            return _s(item)
        if ("booking" in text or "appointment" in text) and booking and not booking.startswith("i didn't see"):
            return _s(item)
        if "closed" in text and _CLOSED_RE.search(_fact_value(facts, "listing.status")):
            return _s(item)
        if "no website" in text and _fact_value(facts, "listing.website") == "none on listing":
            return _s(item)
        # "outside Texas" / "outside Austin": skip only when the listing place
        # is known and clearly does not match. Vague phrases like "the area"
        # are left to the model.
        outside = re.search(r"outside\s+(?:of\s+)?([a-z][a-z\s]{1,40})", text)
        if outside and location not in {"", "unknown"}:
            place = outside.group(1).strip()
            if place and place not in _VAGUE_PLACES and not _listing_matches_place(place, business):
                return _s(item)
    return ""


def _skip_reason(icp: dict | None, facts: dict[str, Fact], business: dict) -> str:
    hit = _disqualifier_hit(icp, facts, business)
    if hit:
        return f'on your rule-out list, "{hit}".'
    blob = _site_blob(facts, _s(business.get("name")))
    if "site.franchise" in facts or _FRANCHISE_RE.search(blob):
        return "This looks like a franchise, not an independent shop."
    locations = _fact_value(facts, "unknown.locations")
    if locations not in {"", "unknown"} and (
        _LOCATIONS_RE.search(locations) or re.search(r"\b([2-9]|\d{2,})\b", locations)
    ):
        return "This looks like a many-location firm, not a single shop."
    reviews = _int(_fact_value(facts, "listing.reviews"))
    size = _icp_dict(icp).get("company_size_signals") or []
    size_blob = " ".join(str(item) for item in (size if isinstance(size, list) else [size])).lower()
    cap = google_review_cap(size)
    if (
        reviews
        and reviews >= 1000
        and cap is None
        and any(word in size_blob for word in ("small", "owner-operated", "owner operated"))
    ):
        return "The review count points to a larger firm than a small owner-run shop."
    return ""


def _override_qualification(
    qualification: dict[str, Any],
    facts: dict[str, Fact],
    contacts: list[dict],
    business: dict,
) -> dict[str, Any]:
    reachable = dict(qualification.get("reachable") or _unknown_check())
    first = _fact_value(facts, "contact.first_name").lower()
    title = _fact_value(facts, "contact.title").lower()
    unnamed = first in {"", "unknown"} or title in _GENERIC_TITLES
    phone = _phone_shown(facts) or bool(_s(business.get("phone"))) or _has_phone(business, contacts)
    if unnamed and phone and reachable.get("rating") == "poor":
        evidence = [fid for fid in ("contact.has_phone", "listing.phone_present", "contact.first_name") if fid in facts]
        qualification["reachable"] = {
            "rating": "mixed",
            "reason": "No named contact, but a phone is listed, so a call can still reach the shop.",
            "evidence": evidence,
        }
    pay = dict(qualification.get("ability_to_pay") or _unknown_check())
    if pay.get("rating") == "unknown":
        bits = []
        evidence = []
        reviews = _fact_value(facts, "listing.reviews")
        if reviews not in {"", "unknown"}:
            bits.append(f"{reviews} Google reviews")
            evidence.append("listing.reviews")
        years = _fact_value(facts, "unknown.years")
        if years not in {"", "unknown"}:
            bits.append(years)
            evidence.append("unknown.years")
        staff = _fact_value(facts, "listing.staff")
        if staff not in {"", "unknown"}:
            bits.append(f"staff count {staff}")
            evidence.append("listing.staff")
        locations = _fact_value(facts, "unknown.locations")
        if locations not in {"", "unknown"}:
            bits.append(locations)
            evidence.append("unknown.locations")
        if "site.financing" in facts:
            bits.append("financing named on the site")
            evidence.append("site.financing")
        if "site.hiring" in facts:
            bits.append("hiring named on the site")
            evidence.append("site.hiring")
        if bits and evidence:
            qualification["ability_to_pay"] = {
                "rating": "mixed",
                "reason": "I infer they can pay from " + ", ".join(bits) + ".",
                "evidence": evidence,
            }
    qualification["questions"] = [
        plain_language(_s(q)) for q in (qualification.get("questions") or []) if _s(q)
    ]
    return qualification


def _skip_why(skip_reason: str, qualification: dict[str, Any]) -> str:
    """The plainest known reason to walk away: a rule, else the weakest check."""
    if skip_reason:
        return skip_reason
    for key in ("fit", "need", "reachable", "ability_to_pay", "timing"):
        check = qualification.get(key) or {}
        if check.get("rating") == "poor" and _s(check.get("reason")):
            return _first_sentence(_s(check.get("reason")))
    for blocker in qualification.get("blockers") or []:
        if _s(blocker.get("text")):
            return _first_sentence(_s(blocker.get("text")))
    return "I found no clear problem to open with."


def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0]


def _founder_headline(
    verdict: str,
    headline: str,
    skip_reason: str,
    qualification: dict[str, Any],
) -> str:
    if verdict == "skip":
        return _clip_words(plain_language(f"Not worth a call: {_skip_why(skip_reason, qualification)}"), 24)
    text = plain_language(headline)
    low = text.lower()
    if "worth" in low or "call" in low:
        return _clip_words(text, 20)
    need = _s((qualification.get("need") or {}).get("reason"))
    if need:
        return _clip_words(f"Worth a call: {need}", 20)
    return _clip_words(f"Worth a call: {text or 'the listing is worth a short look'}", 20)


def _headline_or_fallback(
    headline: str,
    *,
    verdict: str,
    facts: dict[str, Fact],
    skip_reason: str,
    qualification: dict[str, Any],
) -> str:
    text = _s(headline)
    if verdict == "skip":
        return _founder_headline(verdict, text, skip_reason, qualification)
    if not text:
        return headline_from_facts(verdict, facts, skip_reason)
    text = didnt_see_rule(_founder_headline(verdict, text, skip_reason, qualification))
    if inferred_without_facts(text, facts):
        return headline_from_facts(verdict, facts, skip_reason)
    return text


def _restore_need(qualification: dict[str, Any], angles: list[dict]) -> None:
    """A dropped sentence is not a missing need: verified angles still prove one."""
    need = qualification.get("need") or {}
    if need.get("rating") == "unknown" and need.get("reason") == _NOT_CITED and len(angles) >= 2:
        best = angles[0]
        qualification["need"] = {
            "rating": "mixed",
            "reason": best["hook"],
            "evidence": list(best["evidence"]),
        }


_CHECK_POINTS = {"good": 20, "mixed": 13, "unknown": 6, "poor": 0}


def _apply_verdict(
    verdict: str,
    qualification: dict[str, Any],
    skip_reason: str,
    angle_count: int,
) -> tuple[str, int]:
    """Verdict and score from the five checks; the model's own verdict can only say skip.

    Models rate nearly every lead "possible", which would qualify nobody.
    """

    def rating(key: str) -> str:
        return _s((qualification.get(key) or {}).get("rating")) or "unknown"

    score = sum(_CHECK_POINTS.get(rating(key), 6) for key in _CHECK_KEYS)
    if skip_reason:
        return "skip", min(score, 25)
    if verdict == "skip" or "poor" in (rating("fit"), rating("need")):
        return "skip", min(score, 40)
    usable = {"good", "mixed"}
    need_proven = rating("need") in usable and bool((qualification.get("need") or {}).get("evidence"))
    if (
        rating("fit") == "good"
        and need_proven
        and rating("ability_to_pay") != "poor"
        and rating("reachable") in usable
        and angle_count >= 2
    ):
        return "strong", score
    return "possible", min(score, 59)


def _sanitize_services(
    raw: Any,
    suggested: list[dict],
    facts: dict[str, Fact],
) -> list[dict]:
    by_key = {row["key"]: row for row in suggested}
    ordered: list[dict] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            key = _s(item.get("key"))
            base = by_key.get(key)
            if not base or key in seen:
                continue
            evidence = _clean_evidence(item.get("evidence"), facts) or list(base["evidence"])
            reason = didnt_see_rule(_s(item.get("reason")) or base["reason"])
            if (
                not _text_supported(reason, evidence, facts)
                or _banned_left(reason)
                or inferred_without_facts(reason, facts)
            ):
                reason = base["reason"]
                evidence = list(base["evidence"])
            try:
                conf = float(item.get("confidence", base["confidence"]))
            except (TypeError, ValueError):
                conf = float(base["confidence"])
            ordered.append(
                {
                    "key": key,
                    "label": SERVICE_LABELS[key],
                    "reason": reason,
                    "evidence": evidence,
                    "confidence": max(0.0, min(1.0, conf)),
                    "offered": bool(base["offered"]),
                    "profile_service": base["profile_service"],
                }
            )
            seen.add(key)
    for row in suggested:
        if row["key"] not in seen:
            ordered.append(dict(row))
            seen.add(row["key"])
    ordered.sort(key=lambda row: (not row["offered"],))
    return ordered[:3]


def _angle_problem_key(angle: dict[str, Any]) -> str:
    blob = f"{angle.get('title', '')} {angle.get('hook', '')} {angle.get('service_key', '')}".lower()
    blob = re.sub(r"[^a-z0-9\s]", " ", blob)
    words = [w for w in blob.split() if w not in {"the", "a", "an", "to", "for", "and", "of", "on"}]
    return " ".join(words[:8])


def _chat_only_angle(angle: dict[str, Any]) -> bool:
    evidence = [str(fid) for fid in (angle.get("evidence") or [])]
    blob = f"{angle.get('title', '')} {angle.get('hook', '')}".lower()
    if evidence and set(evidence) <= {"site.chat"}:
        return True
    if "chat" in blob and "site.chat" in evidence and not any(
        fid in evidence for fid in ("site.booking", "site.form", "site.emergency", "listing.reviews")
    ):
        return True
    return False


def _cost_ok(cost: str) -> bool:
    text = _s(cost)
    if not text:
        return False
    if _numbers_in(text):
        return False
    if _ABS_COST_RE.search(text):
        return False
    if "missed call" in text.lower():
        return False
    if _banned_left(text):
        return False
    return True


def _default_cost(angle: dict[str, Any]) -> str:
    key = angle.get("service_key")
    if key == "booking":
        return "someone who wants a time still has to call or wait for a reply"
    if key == "google_profile":
        return "someone comparing shops sees the reviews, then little of the work"
    if key == "voice_agent":
        return "someone who would rather not call has no quick way to get an answer"
    if key == "website":
        return "a searcher only sees the listing card and has nowhere else to go"
    return "a customer has to take an extra step before the job is booked"


def _angle_rank(angle: dict[str, Any], suggested: list[dict]) -> tuple:
    evidence = set(angle.get("evidence") or [])
    contrast = 0
    if "listing.reviews" in evidence and (
        "listing.photos" in evidence or "site.booking" in evidence or "site.headings" in evidence
    ):
        contrast += 5
    if any(str(fid).startswith("page.") or fid in {"site.headings", "site.meta", "site.family"} for fid in evidence):
        contrast += 3
    if '"' in _s(angle.get("hook")) or "'" in _s(angle.get("hook")):
        contrast += 1
    offered = any(row.get("key") == angle.get("service_key") and row.get("offered") for row in suggested)
    return (-contrast, 0 if offered else 1, angle.get("service_key") or "")


def _sanitize_angles(
    raw: Any,
    facts: dict[str, Fact],
    verdict: str,
    suggested: list[dict] | None = None,
) -> list[dict]:
    if verdict == "skip":
        return []
    if not isinstance(raw, list):
        return []
    suggested = suggested or []
    kept: list[dict] = []
    problems: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        evidence = _clean_evidence(item.get("evidence"), facts)
        hook = plain_language(_s(item.get("hook") or item.get("title")))
        title = plain_language(_s(item.get("title")) or hook[:60])
        why_now = plain_language(_s(item.get("why_now")))
        cost = plain_language(_s(item.get("cost")))
        avoid = plain_language(_s(item.get("avoid")))
        service_key = _s(item.get("service_key"))
        if service_key not in SERVICE_LABELS:
            continue
        if not _text_supported(hook, evidence, facts) or _banned_left(hook):
            continue
        if copies_example_text(hook) or copies_example_text(cost) or copies_example_text(title):
            continue
        if title and (
            _numbers_in(title) - _cited_numbers(facts, evidence) or _banned_left(title)
        ):
            title = hook[:60]
        if title and not _text_supported(title, evidence, facts):
            title = hook[:60]
        if why_now and (
            _WHY_NOW_FILLER_RE.search(why_now) or not _text_supported(why_now, evidence, facts)
        ):
            why_now = ""
        if not _cost_ok(cost):
            cost = _default_cost({"service_key": service_key})
        angle = {
            "id": f"a{len(kept) + 1}",
            "title": title,
            "hook": hook,
            "cost": cost,
            "why_now": why_now,
            "service_key": service_key,
            "evidence": evidence,
            "avoid": avoid,
        }
        if _chat_only_angle(angle):
            continue
        problem = _angle_problem_key(angle)
        if problem in problems:
            continue
        problems.add(problem)
        kept.append(angle)
    kept.sort(key=lambda row: _angle_rank(row, suggested))
    out = kept[:3]
    for i, angle in enumerate(out, start=1):
        angle["id"] = f"a{i}"
    return out


def _collect_claims(brief: dict[str, Any]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []

    def add(cid: str, text: str, evidence: list[str]) -> None:
        if _s(text):
            claims.append({"id": cid, "text": text, "evidence": evidence})

    facts = brief.get("facts") if isinstance(brief.get("facts"), dict) else {}
    headline = _s(brief.get("headline"))
    if headline:
        add("headline", headline, _headline_evidence(headline, facts))

    analysis = brief.get("analysis") or {}
    for key in ("what_they_do", "who_they_serve", "how_customers_reach_them"):
        claim = analysis.get(key) or {}
        if isinstance(claim, dict):
            add(f"analysis.{key}", _s(claim.get("text")), list(claim.get("evidence") or []))
    for i, claim in enumerate(analysis.get("working") or []):
        add(f"analysis.working.{i}", _s(claim.get("text")), list(claim.get("evidence") or []))
    first_job = analysis.get("first_job") or {}
    add("analysis.first_job", _s(first_job.get("why")), list(first_job.get("evidence") or []))
    for i, claim in enumerate(analysis.get("missing") or []):
        add(f"analysis.missing.{i}", _s(claim.get("text")), list(claim.get("evidence") or []))
    qual = brief.get("qualification") or {}
    for key in _CHECK_KEYS:
        check = qual.get(key) or {}
        add(f"qualification.{key}", _s(check.get("reason")), list(check.get("evidence") or []))
    for i, claim in enumerate(qual.get("blockers") or []):
        add(f"qualification.blockers.{i}", _s(claim.get("text")), list(claim.get("evidence") or []))
    for i, svc in enumerate(brief.get("services") or []):
        add(f"services.{i}", _s(svc.get("reason")), list(svc.get("evidence") or []))
    for angle in brief.get("angles") or []:
        evidence = list(angle.get("evidence") or [])
        add(f"angles.{angle.get('id')}.title", _s(angle.get("title")), evidence)
        add(f"angles.{angle.get('id')}.hook", _s(angle.get("hook")), evidence)
        if angle.get("why_now"):
            add(f"angles.{angle.get('id')}.why_now", _s(angle.get("why_now")), evidence)
        if angle.get("cost"):
            claims.append(
                {
                    "id": f"angles.{angle.get('id')}.cost",
                    "text": _s(angle.get("cost")),
                    "evidence": evidence,
                    "kind": "cost",
                }
            )
    return claims


def _apply_fact_check(brief: dict[str, Any], unsupported: set[str]) -> dict[str, Any]:
    if "headline" in unsupported:
        brief["headline"] = ""
    analysis = dict(brief.get("analysis") or {})
    for key in ("what_they_do", "who_they_serve", "how_customers_reach_them"):
        if f"analysis.{key}" in unsupported:
            analysis[key] = {"text": "", "evidence": []}
    analysis["working"] = [
        c
        for i, c in enumerate(analysis.get("working") or [])
        if f"analysis.working.{i}" not in unsupported
    ]
    analysis["missing"] = [
        c
        for i, c in enumerate(analysis.get("missing") or [])
        if f"analysis.missing.{i}" not in unsupported
    ]
    if "analysis.first_job" in unsupported:
        analysis["first_job"] = _no_first_job()
    brief["analysis"] = analysis

    qual = dict(brief.get("qualification") or {})
    for key in _CHECK_KEYS:
        if f"qualification.{key}" in unsupported:
            qual[key] = _unknown_check()
    qual["blockers"] = [
        c
        for i, c in enumerate(qual.get("blockers") or [])
        if f"qualification.blockers.{i}" not in unsupported
    ]
    brief["qualification"] = qual

    brief["services"] = [
        s
        for i, s in enumerate(brief.get("services") or [])
        if f"services.{i}" not in unsupported
    ]
    kept_angles = []
    for angle in brief.get("angles") or []:
        aid = angle.get("id")
        if f"angles.{aid}.hook" in unsupported or f"angles.{aid}.title" in unsupported:
            continue
        if f"angles.{aid}.cost" in unsupported:
            continue
        if f"angles.{aid}.why_now" in unsupported:
            angle = dict(angle)
            angle["why_now"] = ""
        kept_angles.append(angle)
    for i, angle in enumerate(kept_angles, start=1):
        angle["id"] = f"a{i}"
    brief["angles"] = kept_angles
    return brief


def _empty_analysis() -> dict[str, Any]:
    blank = {"text": "", "evidence": []}
    return {
        "what_they_do": dict(blank),
        "who_they_serve": dict(blank),
        "how_customers_reach_them": dict(blank),
        "working": [],
        "missing": [],
        "unknown": [],
        "first_job": _no_first_job(),
    }


def _no_first_job() -> dict[str, Any]:
    return {"offer": "", "why": "", "then": "", "evidence": []}


def _first_job(raw: Any, facts: dict[str, Fact], profile: dict | None) -> dict[str, Any]:
    """One small paid job to earn trust, and what it can grow into."""
    if not isinstance(raw, dict):
        return _no_first_job()
    offer, why, then = (plain_language(_s(raw.get(key))) for key in ("offer", "why", "then"))
    evidence = _clean_evidence(raw.get("evidence"), facts)
    text = f"{offer} {then}"
    prices = _numbers_in(text) - _numbers_in(_s((profile or {}).get("pricing")))
    if (
        not offer
        or not _text_supported(why, evidence, facts)
        or _banned_left(f"{text} {why}")
        or inferred_without_facts(why, facts)
        or (prices and re.search(r"[$€£৳]|\b(?:usd|dollars?|taka|bdt)\b", text, re.I))
    ):
        return _no_first_job()
    return {"offer": offer, "why": why, "then": then, "evidence": evidence}


def parse_model_json(raw: str) -> dict:
    """Parse model JSON, including fenced blocks and trailing commas.

    Does not call the model. Raises ValueError when the text is still not an object.
    """
    trimmed = (raw or "").strip()
    fence = _FENCE_RE.search(trimmed)
    body = fence.group(1).strip() if fence else trimmed
    start = body.find("{")
    end = body.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("No JSON object in model response")
    slice_ = body[start : end + 1]
    try:
        parsed = json.loads(slice_)
    except json.JSONDecodeError:
        repaired = _TRAILING_COMMA_RE.sub(r"\1", slice_)
        try:
            parsed = json.loads(repaired)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Could not parse JSON from model response: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Model JSON was not an object")
    return parsed


def _parse_brief_payload(raw: str) -> dict[str, Any]:
    parsed = parse_model_json(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Brief JSON was not an object")
    if _s(parsed.get("verdict")).lower() not in _VERDICTS or not parsed.get("qualification"):
        raise ValueError("The model returned an incomplete analysis")
    model = BriefLlmOutput.model_validate(parsed)
    data = model.model_dump()
    # Keep original nested dicts; TolerantModel may coerce oddly.
    data["analysis"] = parsed.get("analysis") if isinstance(parsed.get("analysis"), dict) else {}
    data["qualification"] = (
        parsed.get("qualification") if isinstance(parsed.get("qualification"), dict) else {}
    )
    data["services"] = parsed.get("services") if isinstance(parsed.get("services"), list) else []
    data["angles"] = parsed.get("angles") if isinstance(parsed.get("angles"), list) else []
    data["verdict"] = _s(parsed.get("verdict") or data.get("verdict")).lower()
    data["headline"] = _s(parsed.get("headline") or data.get("headline"))
    try:
        data["verdict_score"] = float(parsed.get("verdict_score", data.get("verdict_score") or 0))
    except (TypeError, ValueError):
        data["verdict_score"] = 0
    return data


async def _complete_json(
    env: Any,
    *,
    task: str,
    messages: list[dict],
    max_tokens: int,
    operation: str,
) -> tuple[dict[str, Any], str, str]:
    schema = _TASK_JSON_SCHEMAS.get(task)

    async def _call(msgs: list[dict], op: str) -> tuple[str, str]:
        text, plan = await chat_complete(
            env,
            task=task,
            messages=msgs,
            max_tokens=max_tokens,
            operation=op,
            json_schema=schema,
            reasoning=False,
        )
        return text, getattr(plan, "model", "") or ""

    try:
        text, model_name = await _call(messages, operation)
    except Exception as exc:
        raise ValueError(f"LLM call failed for {task}: {error_text(exc)}") from exc
    try:
        return parse_model_json(text), text, model_name
    except ValueError:
        repair_messages = messages + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": repair_user(text)},
        ]
        try:
            repaired, repair_model = await _call(repair_messages, f"{operation}_repair")
        except Exception as exc:
            raise ValueError(f"LLM repair failed for {task}: {error_text(exc)}") from exc
        model_name = repair_model or model_name
        try:
            return parse_model_json(repaired), repaired, model_name
        except ValueError as exc:
            raise ValueError(f"Could not parse JSON from {task}") from exc


def _skip_brief(
    *,
    business: dict,
    facts: dict[str, Fact],
    reason: str,
    input_hash: str,
) -> dict[str, Any]:
    why_not = f"Not checked. {reason or 'This lead fails the basic rules'}."
    headline = _clip_words(f"Not analysed: {reason or 'this lead fails the basic rules.'}", 20)
    analysis = _empty_analysis()
    analysis["unknown"] = [
        "Years in business: unknown",
        "Number of locations: unknown",
        "Paid ads: unknown",
    ]
    if not _site_was_read(facts):
        analysis["unknown"].append("Website details are unknown because the site was not read.")
    qualification = {
        key: {"rating": "unknown", "reason": why_not, "evidence": []} for key in _CHECK_KEYS
    }
    qualification["blockers"] = []
    qualification["questions"] = [
        "Is this still worth a conversation?",
        "Who decides on tools like this?",
    ]
    return {
        "business_id": _s(business.get("id")),
        "verdict": "skip",
        "verdict_score": 10,
        "headline": headline,
        "analysis": analysis,
        "qualification": qualification,
        "services": [],
        "angles": [],
        "pitch": None,
        "facts": facts,
        "models": {"brief": "", "check": "", "pitch": ""},
        "input_hash": input_hash,
        "error": "",
    }


def _safe_contact_for_model(contacts: list[dict]) -> dict[str, str]:
    primary = _primary_contact(contacts) or {}
    first = _s(primary.get("first_name"))
    if not first:
        full = _s(primary.get("full_name"))
        first = full.split()[0] if full else ""
    return {
        "first_name": first,
        "title": _s(primary.get("title")),
        "has_email": "yes" if any(isinstance(c, dict) and _s(c.get("email")) for c in contacts) else "no",
        "has_phone": "yes" if any(isinstance(c, dict) and _s(c.get("phone")) for c in contacts) else "no",
    }


def _facts_for_model(facts: dict[str, Fact]) -> dict[str, Fact]:
    """Facts are already free of emails and phone numbers; still strip any leak."""
    clean: dict[str, Fact] = {}
    for fid, row in facts.items():
        value = _EMAIL_RE.sub("[email withheld]", _s(row.get("value")))
        # Do not strip short numbers like review counts; strip long phone-like runs.
        value = _PHONE_RE.sub(
            lambda m: m.group(0) if len(re.sub(r"\D", "", m.group(0))) < 7 else "[phone withheld]",
            value,
        )
        clean[fid] = {"label": _s(row.get("label")), "value": value, "source": _s(row.get("source"))}
    return clean


async def generate_brief(
    env,
    *,
    business,
    research,
    contacts,
    enrichment,
    profile,
    icp,
) -> dict:
    """Build a brief dict without id/status/timestamps. Raises ValueError on failure."""
    business = business or {}
    contacts = list(contacts or [])
    facts = build_facts(business, research, contacts, enrichment)
    input_hash = brief_input_hash(
        business=business,
        research=research,
        contacts=contacts,
        enrichment=enrichment,
        profile=profile,
        icp=icp,
    )
    ok, reason = passes_basic_rules(business, facts, contacts)
    if not ok:
        return _skip_brief(business=business, facts=facts, reason=reason, input_hash=input_hash)

    suggested = suggest_services(facts, profile)
    model_facts = _facts_for_model(facts)
    messages = [
        {"role": "system", "content": brief_system(profile)},
        {
            "role": "user",
            "content": brief_user(
                facts=model_facts,
                suggested_services=suggested,
                profile=profile,
                icp=icp,
                basic_ok=True,
                basic_reason="",
            ),
        },
    ]
    parsed, _raw, brief_model = await _complete_json(
        env,
        task="lead_brief",
        messages=messages,
        max_tokens=BRIEF_MAX_TOKENS,
        operation="lead_brief",
    )
    payload = _parse_brief_payload(json.dumps(parsed))

    analysis_raw = payload.get("analysis") if isinstance(payload.get("analysis"), dict) else {}
    analysis = _empty_analysis()
    for key in ("what_they_do", "who_they_serve", "how_customers_reach_them"):
        raw_claim = analysis_raw.get(key)
        if isinstance(raw_claim, list):
            claims = _claims(raw_claim, facts)
            analysis[key] = claims[0] if claims else {"text": "", "evidence": []}
        else:
            claim = _claim(raw_claim, facts)
            analysis[key] = claim or {"text": "", "evidence": []}
    analysis["working"] = _claims(analysis_raw.get("working"), facts)
    analysis["missing"] = _claims(analysis_raw.get("missing"), facts)
    unknown = analysis_raw.get("unknown") if isinstance(analysis_raw.get("unknown"), list) else []
    analysis["unknown"] = [plain_language(_s(u)) for u in unknown if _s(u)]
    analysis = _drop_unread_site_gaps(analysis, facts)
    analysis["first_job"] = _first_job(analysis_raw.get("first_job"), facts, profile)

    qual_raw = payload.get("qualification") if isinstance(payload.get("qualification"), dict) else {}
    qualification: dict[str, Any] = {key: _check(qual_raw.get(key), facts) for key in _CHECK_KEYS}
    blockers_raw = qual_raw.get("blockers")
    if isinstance(blockers_raw, dict):
        blockers_raw = [blockers_raw]
    qualification["blockers"] = _claims(blockers_raw, facts)
    questions = qual_raw.get("questions") if isinstance(qual_raw.get("questions"), list) else []
    qualification["questions"] = [plain_language(_s(q)) for q in questions if _s(q)][:4]
    if len(qualification["questions"]) < 2:
        qualification["questions"] = (
            qualification["questions"]
            + [
                "Who decides on this kind of work?",
                "What have they already tried?",
            ]
        )[: max(2, len(qualification["questions"]))]
        qualification["questions"] = qualification["questions"][:4]

    services = _sanitize_services(payload.get("services"), suggested, facts)
    verdict_in = _s(payload.get("verdict")).lower()
    skip_reason = _skip_reason(icp, facts, business)
    qualification = _override_qualification(qualification, facts, contacts, business)
    angles = _sanitize_angles(
        payload.get("angles"), facts, "possible" if verdict_in != "skip" else "skip", suggested
    )

    brief: dict[str, Any] = {
        "business_id": _s(business.get("id")),
        "verdict": verdict_in if verdict_in in _VERDICTS else "possible",
        "verdict_score": payload.get("verdict_score") or 0,
        "headline": _clip_words(
            didnt_see_rule(_s(payload.get("headline")) or _s(business.get("name")) or "Lead brief"),
            20,
        ),
        "analysis": analysis,
        "qualification": qualification,
        "services": services,
        "angles": angles,
        "pitch": None,
        "facts": facts,
        "models": {"brief": brief_model, "check": "", "pitch": ""},
        "input_hash": input_hash,
        "error": "",
    }
    if inferred_without_facts(brief["headline"], facts):
        brief["headline"] = ""

    claims = _collect_claims(brief)
    check_model = ""
    unsupported: set[str] = set()
    if claims:
        try:
            pending = claims
            # The checker sometimes stops early. Ask once more, only for what it skipped.
            for _attempt in range(2):
                parsed_check, _ctext, check_model = await _complete_json(
                    env,
                    task="fact_check",
                    messages=[
                        {"role": "system", "content": fact_check_system()},
                        {
                            "role": "user",
                            "content": fact_check_user(
                                pending, {**model_facts, **seller_facts(profile, icp)}
                            ),
                        },
                    ],
                    max_tokens=_CHECK_TOKENS,
                    operation="fact_check",
                )
                rows = parsed_check.get("claims") if isinstance(parsed_check, dict) else None
                verdicts = {
                    _s(row.get("id")): _s(row.get("verdict")).lower()
                    for row in (rows if isinstance(rows, list) else [])
                    if isinstance(row, dict)
                }
                unsupported |= {
                    claim["id"] for claim in pending if verdicts.get(claim["id"]) == "wrong"
                }
                pending = [
                    claim
                    for claim in pending
                    if verdicts.get(claim["id"]) not in {"ok", "opinion", "wrong"}
                ]
                if not pending:
                    break
            if len(pending) * 2 > len(claims):
                raise ValueError(f"fact check skipped {len(pending)} of {len(claims)} claims")
            unsupported |= {claim["id"] for claim in pending}
        except ValueError as exc:
            # Rule-checked claims are still shown; an empty check model marks them as not double-checked.
            check_model = ""
            log_event("lead_brief_unchecked", business_id=brief["business_id"], error=error_text(exc))
    brief = _apply_fact_check(brief, unsupported)
    brief["models"]["check"] = check_model
    brief["qualification"] = _override_qualification(
        brief["qualification"], facts, contacts, business
    )

    # Re-apply unread-site rule after drops.
    brief["analysis"] = _drop_unread_site_gaps(brief["analysis"], facts)
    angles = _sanitize_angles(brief.get("angles"), facts, "possible", suggested)
    _restore_need(brief["qualification"], angles)
    verdict, score = _apply_verdict(
        brief["verdict"], brief["qualification"], skip_reason, len(angles)
    )
    brief["verdict"] = verdict
    brief["verdict_score"] = score
    brief["angles"] = [] if verdict == "skip" else angles
    brief["headline"] = _headline_or_fallback(
        brief.get("headline") or "",
        verdict=verdict,
        facts=facts,
        skip_reason=skip_reason,
        qualification=brief["qualification"],
    )
    # Headline numbers must appear in some fact.
    all_nums = set()
    for row in facts.values():
        all_nums |= _numbers_in(row.get("value") or "")
        all_nums |= _numbers_in(row.get("label") or "")
    if _numbers_in(brief["headline"]) - all_nums:
        brief["headline"] = headline_from_facts(verdict, facts, skip_reason)
        if _numbers_in(brief["headline"]) - all_nums:
            brief["headline"] = (
                "Not worth a call: I found no clear problem to open with."
                if verdict == "skip"
                else "Worth a call: the listing is worth a short look."
            )
    return brief


def clean_model_brief(
    raw: str | dict,
    *,
    business: dict,
    research: dict | None,
    contacts: list[dict],
    enrichment: dict | None,
    profile: dict | None,
    icp: dict | None,
) -> dict[str, Any]:
    """Parse and apply the same local clean-up as production, without a fact-check call."""
    business = business or {}
    contacts = list(contacts or [])
    facts = build_facts(business, research, contacts, enrichment)
    parsed = raw if isinstance(raw, dict) else parse_model_json(str(raw))
    payload = _parse_brief_payload(json.dumps(parsed))
    suggested = suggest_services(facts, profile)
    analysis_raw = payload.get("analysis") if isinstance(payload.get("analysis"), dict) else {}
    analysis = _empty_analysis()
    for key in ("what_they_do", "who_they_serve", "how_customers_reach_them"):
        raw_claim = analysis_raw.get(key)
        if isinstance(raw_claim, list):
            claims = _claims(raw_claim, facts)
            analysis[key] = claims[0] if claims else {"text": "", "evidence": []}
        else:
            claim = _claim(raw_claim, facts)
            analysis[key] = claim or {"text": "", "evidence": []}
    analysis["working"] = _claims(analysis_raw.get("working"), facts)
    analysis["missing"] = _claims(analysis_raw.get("missing"), facts)
    unknown = analysis_raw.get("unknown") if isinstance(analysis_raw.get("unknown"), list) else []
    analysis["unknown"] = [plain_language(_s(u)) for u in unknown if _s(u)]
    analysis = _drop_unread_site_gaps(analysis, facts)
    analysis["first_job"] = _first_job(analysis_raw.get("first_job"), facts, profile)
    qual_raw = payload.get("qualification") if isinstance(payload.get("qualification"), dict) else {}
    qualification: dict[str, Any] = {key: _check(qual_raw.get(key), facts) for key in _CHECK_KEYS}
    blockers_raw = qual_raw.get("blockers")
    if isinstance(blockers_raw, dict):
        blockers_raw = [blockers_raw]
    qualification["blockers"] = _claims(blockers_raw, facts)
    questions = qual_raw.get("questions") if isinstance(qual_raw.get("questions"), list) else []
    qualification["questions"] = [plain_language(_s(q)) for q in questions if _s(q)][:4]
    qualification = _override_qualification(qualification, facts, contacts, business)
    services = _sanitize_services(payload.get("services"), suggested, facts)
    skip_reason = _skip_reason(icp, facts, business)
    verdict_in = _s(payload.get("verdict")).lower()
    angles = _sanitize_angles(payload.get("angles"), facts, "possible", suggested)
    _restore_need(qualification, angles)
    verdict, score = _apply_verdict(verdict_in, qualification, skip_reason, len(angles))
    if verdict == "skip":
        angles = []
    raw_headline = didnt_see_rule(_s(payload.get("headline")))
    if inferred_without_facts(raw_headline, facts):
        raw_headline = ""
    headline = _headline_or_fallback(
        raw_headline,
        verdict=verdict,
        facts=facts,
        skip_reason=skip_reason,
        qualification=qualification,
    )
    return {
        "verdict": verdict,
        "verdict_score": score,
        "headline": headline,
        "analysis": analysis,
        "qualification": qualification,
        "services": services,
        "angles": angles,
        "facts": facts,
        "suggested_services": suggested,
    }


def _word_count(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def _sanitize_pitch_text(text: str, facts: dict[str, Fact], contacts: list[dict], limit: int | None) -> str:
    cleaned = plain_language(_strip_placeholders(_scrub_secrets(text, contacts)))
    # Drop sentences with numbers not in any fact.
    allowed: set[str] = set()
    for row in facts.values():
        allowed |= _numbers_in(row.get("value") or "")
        allowed |= _numbers_in(row.get("label") or "")
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    kept = []
    for part in parts:
        nums = _numbers_in(part)
        if nums - allowed:
            continue
        kept.append(part)
    cleaned = " ".join(kept).strip()
    if limit is not None:
        cleaned = _clip_words(cleaned, limit)
    return cleaned


async def generate_pitch(env, *, brief, angle_id, business, contacts, profile) -> dict:
    """Return the pitch object for one chosen angle."""
    brief = brief or {}
    contacts = list(contacts or [])
    facts = brief.get("facts") if isinstance(brief.get("facts"), dict) else {}
    if not facts:
        facts = build_facts(business or {}, None, contacts, None)
    angles = brief.get("angles") if isinstance(brief.get("angles"), list) else []
    angle = next((a for a in angles if isinstance(a, dict) and a.get("id") == angle_id), None)
    if angle is None:
        raise ValueError(f"Unknown angle_id {angle_id!r}")

    messages = [
        {"role": "system", "content": pitch_system(profile)},
        {
            "role": "user",
            "content": pitch_user(
                brief=brief,
                angle=angle,
                facts=_facts_for_model(facts),
                contact=_safe_contact_for_model(contacts),
                profile=profile,
            ),
        },
    ]
    parsed, _raw, _model = await _complete_json(
        env, task="pitch", messages=messages, max_tokens=_PITCH_TOKENS, operation="pitch"
    )
    output = PitchLlmOutput.model_validate(parsed if isinstance(parsed, dict) else {})
    objections_raw = parsed.get("objections") if isinstance(parsed, dict) else output.objections
    objections: list[dict[str, str]] = []
    if isinstance(objections_raw, list):
        for item in objections_raw:
            if not isinstance(item, dict):
                continue
            objection = _sanitize_pitch_text(_s(item.get("objection")), facts, contacts, None)
            answer = _sanitize_pitch_text(_s(item.get("answer") or item.get("response")), facts, contacts, None)
            if objection and answer:
                objections.append({"objection": objection, "answer": answer})
            if len(objections) == 3:
                break
    pitch = {
        "angle_id": angle_id,
        "call_opener": _sanitize_pitch_text(
            _s((parsed or {}).get("call_opener") or output.call_opener), facts, contacts, 34
        ),
        "email_subject": _sanitize_pitch_text(
            _s((parsed or {}).get("email_subject") or output.email_subject), facts, contacts, 12
        ),
        "email_body": _sanitize_pitch_text(
            _s((parsed or {}).get("email_body") or output.email_body), facts, contacts, 89
        ),
        "follow_up": _sanitize_pitch_text(
            _s((parsed or {}).get("follow_up") or output.follow_up), facts, contacts, 89
        ),
        "objections": objections[:3],
        "next_step": _sanitize_pitch_text(
            _s((parsed or {}).get("next_step") or output.next_step), facts, contacts, 30
        ),
    }
    if not pitch["call_opener"] or not pitch["email_body"]:
        raise ValueError("Pitch was empty after removing unsupported claims")
    pitch_text = " ".join(
        [
            pitch["call_opener"],
            pitch["email_subject"],
            pitch["email_body"],
            pitch["follow_up"],
            pitch["next_step"],
            *[
                f"{row['objection']} {row['answer']}"
                for row in pitch["objections"]
            ],
        ]
    )
    if _PLACEHOLDER_RE.search(pitch_text):
        raise ValueError("Pitch still contained placeholders")
    return pitch
