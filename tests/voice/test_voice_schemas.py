"""Accept/reject checks for voice Pydantic boundary models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from neocortex.voice.schemas import (
    CallProgressQuery,
    CallStatusQuery,
    CallTasksQuery,
    CreateCallTaskBody,
    DispatchCallBody,
    DropCallBody,
    GateReportBody,
    InternalLooseBody,
    KnowledgeSearchBody,
    LiveKitParticipant,
    LiveKitRoom,
    MetricsBody,
    NotifyBody,
    PageQuery,
    PatchCallTaskBody,
    ProfileQuery,
    RecordingFileQuery,
    RecordingUploadBody,
    RecordingsQuery,
    RedialBody,
    SandboxTokenBody,
    SettingsPatchBody,
    ShiftQuery,
    TextsQuery,
    ZadarmaBalance,
    ZadarmaSmsFields,
)


def _message(exc: ValidationError) -> str:
    err = exc.errors()[0]
    msg = str(err.get("msg") or "")
    return msg.removeprefix("Value error, ")


def test_create_call_task_accepts_and_rejects():
    body = CreateCallTaskBody.model_validate(
        {"phone": "+15551234567", "company_profile_id": "prof_1"}
    )
    assert body.phone == "+15551234567"
    with pytest.raises(ValidationError) as missing_phone:
        CreateCallTaskBody.model_validate({"company_profile_id": "prof_1"})
    assert _message(missing_phone.value) == "Phone is required"
    with pytest.raises(ValidationError) as missing_profile:
        CreateCallTaskBody.model_validate({"phone": "+15551234567"})
    assert _message(missing_profile.value) == "company_profile_id is required"


def test_dispatch_call_body_order_and_messages():
    DispatchCallBody.model_validate(
        {"phone": "+15551234567", "company_profile_id": "prof_1", "extra": 1}
    )
    with pytest.raises(ValidationError) as phone:
        DispatchCallBody.model_validate({"company_profile_id": "prof_1"})
    assert _message(phone.value) == "Phone is required"
    with pytest.raises(ValidationError) as profile:
        DispatchCallBody.model_validate({"phone": "+15551234567"})
    assert _message(profile.value) == "company_profile_id is required"


def test_sandbox_token_requires_profile():
    SandboxTokenBody.model_validate({"company_profile_id": "prof_1"})
    with pytest.raises(ValidationError) as exc:
        SandboxTokenBody.model_validate({})
    assert _message(exc.value) == "company_profile_id is required"


def test_settings_patch_rejects_bad_engine_and_model():
    SettingsPatchBody.model_validate({"persona_name": "Ada", "voice_engine": "pipeline"})
    with pytest.raises(ValidationError) as vad:
        SettingsPatchBody.model_validate({"vad_end_sensitivity": "MID"})
    assert _message(vad.value) == "vad_end_sensitivity must be HIGH or LOW"
    with pytest.raises(ValidationError) as engine:
        SettingsPatchBody.model_validate({"voice_engine": "other"})
    assert _message(engine.value) == "voice_engine must be realtime or pipeline"


def test_notify_body_messages():
    NotifyBody.model_validate({"subject": "Hi", "text": "Body", "to": "a@b.c"})
    with pytest.raises(ValidationError) as subject:
        NotifyBody.model_validate({"text": "Body"})
    assert _message(subject.value) == "subject required"
    with pytest.raises(ValidationError) as text:
        NotifyBody.model_validate({"subject": "Hi"})
    assert _message(text.value) == "text required"
    with pytest.raises(ValidationError) as to:
        NotifyBody.model_validate({"subject": "Hi", "text": "Body", "to": 1})
    assert _message(to.value) == "invalid to"


def test_knowledge_search_and_gates():
    KnowledgeSearchBody.model_validate({"profile_id": "p", "question": "hours?"})
    with pytest.raises(ValidationError) as search:
        KnowledgeSearchBody.model_validate({"profile_id": "p"})
    assert _message(search.value) == "profile_id and question required"
    GateReportBody.model_validate(
        {"gate": "en_hello", "room": "call-1", "jake_voiced": True}
    )
    with pytest.raises(ValidationError) as gate:
        GateReportBody.model_validate({"gate": "nope", "room": "call-1"})
    assert _message(gate.value) == "invalid gate"
    with pytest.raises(ValidationError) as room:
        GateReportBody.model_validate({"gate": "en_hello", "room": "  "})
    assert _message(room.value) == "String must contain at least 1 character(s)"


def test_recording_upload_and_redial():
    RecordingUploadBody.model_validate(
        {
            "room": "call-15551234567-1001",
            "kind": "mix",
            "data_base64": "UklGRg==",
        }
    )
    with pytest.raises(ValidationError) as room:
        RecordingUploadBody.model_validate(
            {"room": "bad", "kind": "mix", "data_base64": "UklGRg=="}
        )
    assert _message(room.value) == "invalid room"
    with pytest.raises(ValidationError) as kind:
        RecordingUploadBody.model_validate(
            {"room": "call-1", "kind": "other", "data_base64": "UklGRg=="}
        )
    assert _message(kind.value) == "kind must be jake, lead, or mix"
    RedialBody.model_validate({"phone": "+15551234567", "attempt": 2})
    with pytest.raises(ValidationError) as phone:
        RedialBody.model_validate({"phone": "555"})
    assert _message(phone.value) == "Phone must include a country code, e.g. +15551234567"


def test_loose_and_query_models_and_tolerant_third_party():
    PatchCallTaskBody.model_validate({"lead_name": "Pat"})
    DropCallBody.model_validate({"room": "call-1"})
    InternalLooseBody.model_validate({"phone_number": "+1", "extra": True})
    assert CallTasksQuery.model_validate({}).limit == 50
    assert PageQuery.model_validate({"page": "nope"}).page == 1
    assert CallStatusQuery.model_validate({"room": "call-1"}).room == "call-1"
    assert CallProgressQuery.model_validate({}).phone == ""
    assert RecordingsQuery.model_validate({}).room == ""
    assert RecordingFileQuery.model_validate({}).key == ""
    assert TextsQuery.model_validate({}).limit == 20
    assert ShiftQuery.model_validate({}).range == "today"
    assert ProfileQuery.model_validate({}).id == ""
    parsed = ZadarmaSmsFields.model_validate({"event": "SMS", "extra": 1})
    assert parsed.event == "SMS"
    balance = ZadarmaBalance.model_validate({"balance": "1.5", "currency": "USD"})
    assert balance.currency == "USD"
    metrics = MetricsBody.model_validate({"type": "turn", "reply_gap_ms": 12})
    assert metrics.type == "turn"
    room = LiveKitRoom.model_validate({"name": "call-1", "numParticipants": 2})
    assert room.name == "call-1"
    part = LiveKitParticipant.model_validate({"identity": "sip_1"})
    assert part.identity == "sip_1"
    created = CreateCallTaskBody.model_validate(
        {"phone": "+15551234567", "company_profile_id": "  prof_1  "}
    )
    assert created.company_profile_id == "prof_1"
