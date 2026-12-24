"""Pydantic models for voice HTTP, webhook, and internal agent boundaries.

HTTP bodies keep today's accept/reject set: validators apply the same
`str(x or "")` / trim / list coercions the old handlers used, and the
first failing check raises the exact client message.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from neocortex.api.deps import query_int
from neocortex.schemas import StrictInput, TolerantModel
from neocortex.voice.phone import to_e164


class VoiceInput(StrictInput):
    """Voice HTTP input: unknown fields ignored; coercion stays in validators."""


class LooseObject(BaseModel):
    """Parsed JSON object whose fields are coerced the way today's handlers do."""

    model_config = ConfigDict(extra="allow")


def _js_str(value: Any) -> str:
    """Today's `str(x or "")`."""
    return str(value or "")


def _js_str_or_none(value: Any) -> Any:
    if value is None:
        return None
    return str(value or "")


def _or_empty_list(value: Any) -> Any:
    """Today's `x or []` on create: falsy becomes [], other values stay."""
    return value or []


JsStr = Annotated[str, BeforeValidator(_js_str)]
JsStrOrNone = Annotated[str | None, BeforeValidator(_js_str_or_none)]
OrEmptyList = Annotated[Any, BeforeValidator(_or_empty_list)]


class CreateCallTaskBody(VoiceInput):
    phone: JsStr = ""
    company_profile_id: JsStr = ""
    lead_name: JsStr = ""
    company_name: JsStr = ""
    business_id: JsStr = ""
    call_opener: JsStr = ""
    messaging_angle: JsStr = ""
    pain_points: OrEmptyList = Field(default_factory=list)
    qualification_questions: OrEmptyList = Field(default_factory=list)
    scout_handoff_id: JsStr = ""
    scout_callback_url: JsStr = ""
    scout_callback_secret: JsStr = ""
    consent_ref: JsStr = ""
    auto_dial: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        parsed = to_e164(str(data.get("phone") or ""))
        if not parsed["ok"]:
            raise ValueError(parsed["error"])
        if not str(data.get("company_profile_id") or "").strip():
            raise ValueError("company_profile_id is required")
        return data

    @model_validator(mode="after")
    def coerce(self) -> CreateCallTaskBody:
        parsed = to_e164(self.phone)
        if parsed["ok"]:
            self.phone = parsed["phone"]
        self.company_profile_id = self.company_profile_id.strip()
        self.consent_ref = self.consent_ref.strip()
        return self


class PatchCallTaskBody(VoiceInput):
    phone: Any = None
    lead_name: JsStrOrNone = None
    company_name: JsStrOrNone = None
    company_profile_id: Any = None
    call_opener: JsStrOrNone = None
    messaging_angle: JsStrOrNone = None
    pain_points: Any = None
    qualification_questions: Any = None
    consent_ref: Any = None


class DispatchCallBody(LooseObject):
    phone: Any = None
    company_profile_id: JsStr = ""
    language: Any = None
    market: Any = None
    attempt: Any = None
    lead_name: Any = None
    requested_service: Any = None
    service_type: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not str(data.get("phone") or "").strip():
            raise ValueError("Phone is required")
        if not str(data.get("company_profile_id") or "").strip():
            raise ValueError("company_profile_id is required")
        parsed = to_e164(data.get("phone"))
        if not parsed["ok"]:
            raise ValueError(parsed["error"])
        return data


class DropCallBody(VoiceInput):
    room: JsStr = ""


class SandboxTokenBody(LooseObject):
    company_profile_id: JsStr = ""
    language: Any = None
    market: Any = None
    lead_name: Any = None
    hello_test: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if not str(data.get("company_profile_id") or "").strip():
            raise ValueError("company_profile_id is required")
        return data


class SettingsPatchBody(VoiceInput):
    persona_name: Any = None
    voice: Any = None
    language: Any = None
    market: Any = None
    timezone: Any = None
    time_format: Any = None
    vad_silence_ms: Any = None
    vad_end_sensitivity: Any = None
    vad_prefix_padding_ms: Any = None
    voice_engine: Any = None
    voice_model: Any = None
    slot_value_usd: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        from neocortex.voice.internal_routes import VOICE_ENGINES, VOICE_MODEL_IDS

        if data.get("vad_end_sensitivity"):
            value = str(data["vad_end_sensitivity"]).upper()
            if value not in ("HIGH", "LOW"):
                raise ValueError("vad_end_sensitivity must be HIGH or LOW")
        if data.get("voice_engine") is not None:
            engine = str(data["voice_engine"]).strip().lower()
            if engine not in VOICE_ENGINES:
                raise ValueError("voice_engine must be realtime or pipeline")
        if data.get("voice_model") is not None:
            model = str(data["voice_model"]).strip()
            if model not in VOICE_MODEL_IDS:
                raise ValueError(
                    f"voice_model must be one of {', '.join(VOICE_MODEL_IDS)}"
                )
        return data


class NotifyBody(VoiceInput):
    subject: str | None = None
    text: str | None = None
    to: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        subject = data.get("subject")
        text = data.get("text")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("subject required")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text required")
        to = data.get("to")
        if to is not None and not isinstance(to, (str, list)):
            raise ValueError("invalid to")
        return data


class KnowledgeSearchBody(VoiceInput):
    profile_id: JsStr = ""
    question: JsStr = ""

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        profile_id = str(data.get("profile_id") or "").strip()
        question = str(data.get("question") or "").strip()
        if not profile_id or not question:
            raise ValueError("profile_id and question required")
        return data

    @model_validator(mode="after")
    def coerce(self) -> KnowledgeSearchBody:
        self.profile_id = self.profile_id.strip()
        self.question = self.question.strip()
        return self


class GateReportBody(VoiceInput):
    gate: JsStr = ""
    room: JsStr = ""
    jake_voiced: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        from neocortex.voice.gates import is_gate_id

        if not isinstance(data, dict):
            return data
        gate = str(data.get("gate") or "")
        room = str(data.get("room") or "")
        if not is_gate_id(gate):
            raise ValueError("invalid gate")
        if not room.strip():
            raise ValueError("String must contain at least 1 character(s)")
        return data


class InternalLooseBody(LooseObject):
    """Agent JSON: extra keys kept so `{**body, ...}` dispatch stays intact."""


class MetricsBody(LooseObject):
    type: JsStr = ""
    reply_gap_ms: Any = None
    speech_ms: Any = None
    completion_tokens: Any = None
    prompt_tokens: Any = None


class AppointmentCreateBody(LooseObject):
    name: JsStr = ""
    phone: JsStr = ""
    date: JsStr = ""
    time: JsStr = ""
    service: JsStr = ""
    timezone: JsStr = ""


class AppointmentCheckBody(LooseObject):
    date: JsStr = ""
    time: JsStr = ""


class AppointmentNextBody(LooseObject):
    date: JsStr = ""
    time: JsStr = ""
    timezone: Any = None
    market: Any = None


class InternalCallBody(LooseObject):
    phone_number: JsStr = ""
    lead_name: JsStr = ""
    outcome: JsStr = ""
    reason: JsStr = ""
    room: JsStr = ""
    duration_seconds: Any = None
    transcript: JsStr = ""
    call_task_id: JsStr = ""


class ErrorLogBody(LooseObject):
    source: JsStr = ""
    message: JsStr = ""
    detail: JsStr = ""
    level: Any = "error"


class RecordingUploadBody(VoiceInput):
    room: JsStr = ""
    kind: Any = None
    data_base64: JsStr = ""
    content_type: Any = None
    phone: JsStr = ""

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        import re

        if not isinstance(data, dict):
            return data
        room = str(data.get("room") or "").strip()
        if not re.match(r"^(call-|sandbox-)[A-Za-z0-9._-]+$", room):
            raise ValueError("invalid room")
        kind = data.get("kind") if data.get("kind") in ("jake", "lead", "mix") else ""
        if not kind:
            raise ValueError("kind must be jake, lead, or mix")
        if not str(data.get("data_base64") or ""):
            raise ValueError("data_base64 required")
        return data

    @model_validator(mode="after")
    def coerce(self) -> RecordingUploadBody:
        self.room = self.room.strip()
        return self


class RedialBody(LooseObject):
    phone: Any = None
    attempt: Any = None
    language: Any = None
    market: Any = None
    company_profile_id: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        parsed = to_e164(data.get("phone"))
        if not parsed["ok"]:
            raise ValueError(parsed["error"])
        return data


class CallTasksQuery(BaseModel):
    limit: query_int(50) = 50


class PageQuery(BaseModel):
    page: query_int(1) = 1
    limit: query_int(20) = 20


class CallStatusQuery(BaseModel):
    room: str = ""


class CallProgressQuery(BaseModel):
    phone: str = ""
    room: str = ""


class RecordingsQuery(BaseModel):
    room: str = ""
    phone: str = ""


class RecordingFileQuery(BaseModel):
    key: str = ""


class TextsQuery(BaseModel):
    phone: str = ""
    page: query_int(1) = 1
    limit: query_int(20) = 20


class ShiftQuery(BaseModel):
    range: str = "today"


class ProfileQuery(BaseModel):
    id: str = ""


class ZadarmaSmsFields(TolerantModel):
    event: str = ""
    caller_id: str = ""
    caller_did: str = ""
    destination: str = ""
    text: str = ""
    message: str = ""
    result: Any = None


class LiveKitRoom(TolerantModel):
    name: str = ""
    metadata: Any = None
    numParticipants: Any = None
    num_participants: Any = None


class LiveKitParticipant(TolerantModel):
    identity: str = ""
    name: str = ""
    tracks: list[Any] = Field(default_factory=list)


class ZadarmaBalance(TolerantModel):
    balance: Any = None
    currency: Any = None
