"""Workflow payload models."""

from __future__ import annotations

from neocortex.jobs import schemas as jobs_schemas
from neocortex.jobs.schemas import JobPayloadColumn, JobWorkflowPayload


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
