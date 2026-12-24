"""Pydantic models for jobs HTTP and Workflow payloads."""

from __future__ import annotations

from typing import Any

from neocortex.schemas import TolerantModel


class JobWorkflowPayload(TolerantModel):
    job_id: Any = ""


class LeadBriefWorkflowPayload(TolerantModel):
    business_id: Any = ""
    job_id: Any = ""
    mode: Any = "brief"
    force: Any = False
    angle_id: Any = ""


class JobPayloadColumn(TolerantModel):
    """JSON TEXT `jobs.payload_json`. Extra keys stay: payloads are free-form."""

    model_config = TolerantModel.model_config | {"extra": "allow"}
