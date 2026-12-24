"""Tests for knowledge Pydantic models: accept/reject the same inputs as today."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from neocortex.knowledge.schemas import (
    CreateProfileBody,
    EmbeddingApiResult,
    GenerateIcpBody,
    IcpLlmOutput,
    KnowledgeIndexJobPayload,
    KnowledgeIndexPayload,
    PatchDocumentBody,
    PatchProfileBody,
    SearchBody,
    SetIcpStatusBody,
    ToMarkdownResult,
    UploadDocumentBody,
    VectorizeMatch,
    VectorizeMetadata,
    VectorizeQueryResult,
    parse_knowledge_index_payload,
    parse_stored_icp,
    parse_stored_json_list,
    validate_icp_llm_output,
)


def _message(exc: ValidationError) -> str:
    err = exc.errors()[0]
    ctx = err.get("ctx") or {}
    if "error" in ctx:
        return str(ctx["error"])
    msg = str(err.get("msg") or "")
    return msg.removeprefix("Value error, ")


def test_create_profile_accepts_name_and_normalizes_kind():
    body = CreateProfileBody.model_validate({"name": "Jane", "kind": " Agency "})
    assert body.name == "Jane"
    assert body.kind == "agency"


def test_create_profile_rejects_missing_name():
    with pytest.raises(ValidationError) as caught:
        CreateProfileBody.model_validate({})
    assert _message(caught.value) == "name required"


def test_create_profile_rejects_invalid_kind():
    with pytest.raises(ValidationError) as caught:
        CreateProfileBody.model_validate({"name": "Jane", "kind": "studio"})
    assert _message(caught.value) == "kind must be one of: freelancer, agency"


def test_patch_profile_accepts_kind_and_rejects_invalid_kind():
    body = PatchProfileBody.model_validate({"kind": "AGENCY"})
    assert body.kind == "agency"
    with pytest.raises(ValidationError) as caught:
        PatchProfileBody.model_validate({"kind": "enterprise"})
    assert _message(caught.value) == "kind must be one of: freelancer, agency"


def test_upload_document_accepts_partial_body():
    body = UploadDocumentBody.model_validate({"filename": "a.pdf"})
    assert body.filename == "a.pdf"
    assert body.content_base64 is None


def test_patch_document_accepts_reindex_flag():
    body = PatchDocumentBody.model_validate({"reindex": True})
    assert body.reindex is True
    assert "reindex" in body.model_fields_set


def test_search_body_requires_profile_and_question():
    body = SearchBody.model_validate(
        {"profile_id": "prof_1", "question": "hours?", "top_k": 12}
    )
    assert body.top_k == 12
    with pytest.raises(ValidationError) as caught:
        SearchBody.model_validate({"question": "hours?"})
    assert _message(caught.value) == "profile_id and question required"
    with pytest.raises(ValidationError) as caught:
        SearchBody.model_validate({"profile_id": "prof_1"})
    assert _message(caught.value) == "profile_id and question required"


def test_generate_icp_body_requires_profile_and_prompt():
    body = GenerateIcpBody.model_validate(
        {"profile_id": "prof_1", "prompt": "find leads", "title": "T"}
    )
    assert body.title == "T"
    with pytest.raises(ValidationError) as caught:
        GenerateIcpBody.model_validate({"prompt": "find leads"})
    assert _message(caught.value) == "profile_id and prompt required"


def test_set_icp_status_accepts_valid_and_rejects_invalid():
    body = SetIcpStatusBody.model_validate({"status": "approved"})
    assert body.status == "approved"
    with pytest.raises(ValidationError) as caught:
        SetIcpStatusBody.model_validate({"status": "nope"})
    assert _message(caught.value) == "status must be one of ('draft', 'approved', 'archived')"


def test_icp_llm_output_accepts_required_keys_and_keeps_extras():
    parsed = {
        "target_industries": ["hvac"],
        "geographies": [],
        "pain_hypotheses": [],
        "extra_from_model": True,
    }
    assert validate_icp_llm_output(parsed) is parsed
    model = IcpLlmOutput.model_validate(parsed)
    assert model.target_industries == ["hvac"]
    # Stored value is the parsed dict, so extras stay even with extra="ignore".
    assert parsed["extra_from_model"] is True
    assert not model.model_extra


def test_icp_llm_output_rejects_missing_required_keys():
    with pytest.raises(ValidationError):
        IcpLlmOutput.model_validate({"something_else": True})
    with pytest.raises(ValueError, match="model response missing required keys"):
        validate_icp_llm_output({"something_else": True})
    with pytest.raises(
        ValueError, match="repaired model response missing required keys"
    ):
        validate_icp_llm_output({"something_else": True}, repaired=True)


def test_icp_llm_output_ignores_extra_key_with_lone_surrogate():
    parsed = {
        "target_industries": ["hvac"],
        "geographies": [],
        "pain_hypotheses": [],
        "\ud800": True,
    }
    assert validate_icp_llm_output(parsed) is parsed
    model = IcpLlmOutput.model_validate(parsed)
    assert model.target_industries == ["hvac"]
    assert parsed["\ud800"] is True


def test_vectorize_models_accept_today_shapes():
    result = VectorizeQueryResult.model_validate(
        {"matches": [{"score": 0.9, "id": "chk_1", "metadata": {"text": "hi"}}]}
    )
    assert result.matches[0]["id"] == "chk_1"
    match = VectorizeMatch.model_validate({"score": 0.5, "id": "chk_2"})
    assert match.id == "chk_2"
    meta = VectorizeMetadata.model_validate({"text": "snippet", "document_id": "doc_1"})
    assert meta.text == "snippet"


def test_vectorize_models_apply_today_coercions():
    empty = VectorizeQueryResult.model_validate({})
    assert empty.matches == []
    none_matches = VectorizeQueryResult.model_validate({"matches": None})
    assert none_matches.matches == []
    match = VectorizeMatch.model_validate({"score": None, "metadata": None})
    assert match.score == 0
    assert match.id == ""
    assert match.metadata is None
    missing_text = VectorizeMetadata.model_validate({})
    assert missing_text.text == ""
    assert missing_text.document_id == ""
    null_text = VectorizeMetadata.model_validate({"text": None, "document_id": None})
    assert null_text.text == "None"
    assert null_text.document_id == "None"
    coerced = VectorizeMetadata.model_validate({"text": 12, "document_id": 3})
    assert coerced.text == "12"
    assert coerced.document_id == "3"


def test_embedding_and_tomarkdown_models_accept_today_shapes():
    embedded = EmbeddingApiResult.model_validate({"data": [[0.1, 0.2]]})
    assert embedded.data == [[0.1, 0.2]]
    converted = ToMarkdownResult.model_validate({"format": "text", "data": "hello"})
    assert converted.data == "hello"
    errored = ToMarkdownResult.model_validate({"format": "error", "error": "corrupt pdf"})
    assert errored.error == "corrupt pdf"


def test_knowledge_index_payload_requires_document_id():
    payload = parse_knowledge_index_payload({"document_id": "doc_1", "job_id": "job_1"})
    assert payload.document_id == "doc_1"
    assert payload.job_id == "job_1"
    job = KnowledgeIndexJobPayload.model_validate({"document_id": "doc_1"})
    assert job.document_id == "doc_1"
    with pytest.raises(KeyError, match="document_id"):
        KnowledgeIndexPayload.model_validate({})
    null_job = parse_knowledge_index_payload({"document_id": "doc_1", "job_id": None})
    assert null_job.document_id == "doc_1"
    assert null_job.job_id == ""


def test_stored_json_columns_match_previous_parse():
    assert parse_stored_json_list("") == []
    assert parse_stored_json_list(None) == []
    assert parse_stored_json_list('[{"name": "Drain"}]') == [{"name": "Drain"}]
    assert parse_stored_icp("") == {}
    assert parse_stored_icp('{"call_opener": "hi"}') == {"call_opener": "hi"}
    with pytest.raises(json.JSONDecodeError):
        parse_stored_json_list("{not json")
