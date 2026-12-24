"""Pydantic models for the knowledge vertical.

HTTP bodies keep today's accept/reject set. LLM, Vectorize, embeddings,
stored JSON and the index-workflow payload are tolerant: extra keys ignored,
bad optional items dropped, today's coercions applied in validators.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from neocortex.schemas import StrictInput, TolerantModel

VALID_ICP_STATUSES = ("draft", "approved", "archived")
PROFILE_KINDS = ("freelancer", "agency")
DEFAULT_PROFILE_KIND = "freelancer"
INVALID_KIND = "kind must be one of: " + ", ".join(PROFILE_KINDS)
ICP_REQUIRED_KEYS = ("target_industries", "geographies", "pain_hypotheses")


def normalize_kind(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    kind = value.strip().lower()
    return kind if kind in PROFILE_KINDS else None


class CreateProfileBody(StrictInput):
    name: Any = None
    kind: Any = DEFAULT_PROFILE_KIND
    description: Any = ""
    service_areas: Any = ""
    pricing: Any = ""
    hours: Any = ""
    guarantees: Any = ""
    benefits: Any = ""
    booking_rules: Any = ""
    prohibited_claims: Any = ""
    sales_tone: Any = ""
    services: Any = None
    faqs: Any = None
    qualification_questions: Any = None
    objection_responses: Any = None
    escalation_phone: Any = ""
    escalation_email: Any = ""
    website_url: Any = ""

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not data.get("name"):
            raise ValueError("name required")
        kind = normalize_kind(data.get("kind", DEFAULT_PROFILE_KIND))
        if kind is None:
            raise ValueError(INVALID_KIND)
        patched = dict(data)
        patched["kind"] = kind
        return patched


class PatchProfileBody(StrictInput):
    name: Any = None
    kind: Any = None
    description: Any = None
    service_areas: Any = None
    pricing: Any = None
    hours: Any = None
    guarantees: Any = None
    benefits: Any = None
    booking_rules: Any = None
    prohibited_claims: Any = None
    sales_tone: Any = None
    services: Any = None
    faqs: Any = None
    qualification_questions: Any = None
    objection_responses: Any = None
    escalation_phone: Any = None
    escalation_email: Any = None
    website_url: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "kind" in data:
            kind = normalize_kind(data["kind"])
            if kind is None:
                raise ValueError(INVALID_KIND)
            patched = dict(data)
            patched["kind"] = kind
            return patched
        return data


class UploadDocumentBody(StrictInput):
    filename: Any = None
    content_base64: Any = None
    content_type: Any = None


class PatchDocumentBody(StrictInput):
    filename: Any = None
    profile_id: Any = None
    content_base64: Any = None
    content_type: Any = None
    reindex: Any = None


class SearchBody(StrictInput):
    profile_id: Any = None
    question: Any = None
    top_k: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not data.get("profile_id") or not data.get("question"):
            raise ValueError("profile_id and question required")
        return data


class GenerateIcpBody(StrictInput):
    profile_id: Any = None
    prompt: Any = None
    title: Any = ""

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not data.get("profile_id") or not data.get("prompt"):
            raise ValueError("profile_id and prompt required")
        return data


class SetIcpStatusBody(StrictInput):
    status: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        status = data.get("status")
        if status not in VALID_ICP_STATUSES:
            raise ValueError(f"status must be one of {VALID_ICP_STATUSES}")
        return data


class IcpLlmOutput(BaseModel):
    """LLM ICP JSON: required keys must be present. Extra keys stay on the parsed dict."""

    model_config = ConfigDict(extra="ignore")

    target_industries: Any
    geographies: Any
    pain_hypotheses: Any
    company_size_signals: Any = None
    disqualifiers: Any = None
    qualification_questions: Any = None
    messaging_angles: Any = None
    objection_handlers: Any = None
    call_opener: Any = None
    email_opener: Any = None
    discovery_hints: Any = None


class VectorizeMetadata(TolerantModel):
    text: str = ""
    document_id: str = ""
    profile_id: str = ""

    @field_validator("text", "document_id", "profile_id", mode="before")
    @classmethod
    def as_str(cls, value: Any) -> str:
        # `dict.get(key, "")` returns None when the key is present and null;
        # today's code then did `str(None)`.
        if value is None:
            return "None"
        return str(value)

    @model_validator(mode="before")
    @classmethod
    def missing_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        patched = dict(data)
        if "text" not in patched:
            patched["text"] = ""
        if "document_id" not in patched:
            patched["document_id"] = ""
        if "profile_id" not in patched:
            patched["profile_id"] = ""
        return patched


class VectorizeMatch(TolerantModel):
    score: Any = 0
    id: Any = ""
    metadata: Any = None

    @field_validator("score", mode="before")
    @classmethod
    def score_or_zero(cls, value: Any) -> Any:
        return value or 0

    @model_validator(mode="before")
    @classmethod
    def missing_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        patched = dict(data)
        patched.setdefault("score", 0)
        patched.setdefault("id", "")
        return patched


class VectorizeQueryResult(TolerantModel):
    matches: Any = []

    @field_validator("matches", mode="before")
    @classmethod
    def matches_or_empty(cls, value: Any) -> Any:
        return value or []


class EmbeddingApiResult(TolerantModel):
    data: Any = None

    @model_validator(mode="before")
    @classmethod
    def missing_data(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        patched = dict(data)
        patched.setdefault("data", None)
        return patched


class ToMarkdownResult(TolerantModel):
    format: Any = None
    error: Any = None
    data: Any = None

    @model_validator(mode="before")
    @classmethod
    def missing_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        patched = dict(data)
        patched.setdefault("format", None)
        patched.setdefault("error", None)
        patched.setdefault("data", None)
        return patched


class KnowledgeIndexPayload(TolerantModel):
    document_id: Any
    job_id: Any = ""

    @model_validator(mode="before")
    @classmethod
    def old_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "document_id" not in data:
            raise KeyError("document_id")
        patched = dict(data)
        patched["job_id"] = data.get("job_id") or ""
        return patched


class KnowledgeIndexJobPayload(StrictInput):
    document_id: str


_JSON_LIST = TypeAdapter(list[Any])


def parse_stored_json_list(raw: Any) -> Any:
    """Parse a profile JSON TEXT column. Empty -> []. Invalid JSON raises."""
    if not raw:
        return []
    parsed = json.loads(raw)
    if isinstance(parsed, list):
        try:
            return _JSON_LIST.validate_python(parsed)
        except ValidationError:
            return parsed
    return parsed


def parse_stored_icp(raw: Any) -> Any:
    """Parse `icps.icp_json`. Empty -> {}. Invalid JSON raises."""
    if not raw:
        return {}
    parsed = json.loads(raw)
    if isinstance(parsed, dict):
        try:
            IcpLlmOutput.model_validate(parsed)
        except ValidationError:
            pass
        return parsed
    return parsed


def parse_knowledge_index_payload(payload: Any) -> KnowledgeIndexPayload:
    return KnowledgeIndexPayload.model_validate(payload)


def validate_icp_llm_output(parsed: Any, *, repaired: bool = False) -> Any:
    """Accept the same objects `_shape_ok` accepted; return `parsed` unchanged."""
    prefix = "repaired model response" if repaired else "model response"
    missing = f"{prefix} missing required keys {ICP_REQUIRED_KEYS}"
    if not isinstance(parsed, dict) or any(key not in parsed for key in ICP_REQUIRED_KEYS):
        raise ValueError(missing)
    try:
        IcpLlmOutput.model_validate(parsed)
    except ValidationError as exc:
        raise ValueError(missing) from exc
    return parsed
