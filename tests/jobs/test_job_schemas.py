"""Workflow payload models."""

from __future__ import annotations

from neocortex.jobs import schemas as jobs_schemas
from neocortex.jobs.schemas import JobPayloadColumn, JobWorkflowPayload, LeadBriefWorkflowPayload


def test_job_workflow_payload_defaults_missing_job_id():
    payload = JobWorkflowPayload.model_validate({})
    assert payload.job_id == ""
    payload = JobWorkflowPayload.model_validate({"job_id": "abc", "extra": 1})
    assert payload.job_id == "abc"


def test_job_payload_column_keeps_extra_keys():
    parsed = JobPayloadColumn.model_validate({"keep": True, "n": 1})
    assert parsed.model_extra == {"keep": True, "n": 1}
    assert parsed.model_dump() == {"keep": True, "n": 1}


def test_jobs_schemas_do_not_duplicate_domain_workflow_payloads():
    assert not hasattr(jobs_schemas, "KnowledgeIndexPayload")
    assert not hasattr(jobs_schemas, "DiscoveryWorkflowPayload")
    assert not hasattr(jobs_schemas, "BusinessWorkflowPayload")


def test_lead_brief_payload_defaults():
    payload = LeadBriefWorkflowPayload.model_validate({"business_id": "b1"})
    assert payload.mode == "brief"
    assert payload.force is False
    assert payload.angle_id == ""
    payload = LeadBriefWorkflowPayload.model_validate(
        {
            "business_id": "b1",
            "mode": "pitch",
            "angle_id": "a1",
            "force": True,
            "job_id": "j",
        }
    )
    assert payload.mode == "pitch"
    assert payload.angle_id == "a1"
