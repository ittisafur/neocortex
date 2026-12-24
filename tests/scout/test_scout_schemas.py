"""Scout CRM HTTP models: same accept/reject set and messages as the old checks."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from neocortex.scout.schemas import (
    BusinessListQuery,
    CampaignListQuery,
    CreateCampaignBody,
    DiscoverCampaignBody,
    DossierBody,
    DossierContact,
    DossierSnapshot,
    ForceBody,
    HandoffBody,
    IcpBody,
    IcpImportBody,
    validate_filters,
    validate_geography,
)


def _message(exc: ValidationError) -> str:
    err = exc.errors()[0]
    ctx = err.get("ctx") or {}
    if "error" in ctx:
        return str(ctx["error"])
    msg = str(err.get("msg") or "")
    return msg.removeprefix("Value error, ")


def test_create_campaign_accepts_minimal_body():
    body = CreateCampaignBody.model_validate(
        {
            "name": "Plumbers in Texas",
            "industry": "plumbing",
            "geography": {"country": "US", "states": ["TX"]},
        }
    )
    assert body.name == "Plumbers in Texas"
    assert body.geography_parsed["country"] == "US"
    assert body.filters_parsed["max_results"] == 40
    assert body.description_parsed == ""


@pytest.mark.parametrize(
    "payload,message",
    [
        ({"industry": "plumbing", "geography": {"country": "US"}}, "name required (1-200 chars)"),
        (
            {"name": "X", "geography": {"country": "US"}},
            "industry required (1-120 chars)",
        ),
        (
            {"name": "X", "industry": "plumbing", "geography": {}},
            "geography.country required",
        ),
        (
            {
                "name": "X",
                "industry": "plumbing",
                "geography": {"country": "US"},
                "filters": {"max_results": 999},
            },
            "filters.max_results must be an int in 1..200",
        ),
        (
            {
                "name": "X",
                "industry": "plumbing",
                "geography": {"country": "Bangladesh"},
            },
            "geography.country must be an ISO 3166-1 alpha-2 code",
        ),
    ],
)
def test_create_campaign_rejects_with_old_messages(payload, message):
    with pytest.raises(ValidationError) as caught:
        CreateCampaignBody.model_validate(payload)
    assert _message(caught.value) == message


def test_discover_accepts_missing_max_results_and_rejects_negative():
    body = DiscoverCampaignBody.model_validate({})
    assert body.max_results_resolved == 0
    with pytest.raises(ValidationError) as caught:
        DiscoverCampaignBody.model_validate({"max_results": -1})
    assert _message(caught.value) == "max_results must be an int in 1..200"


def test_handoff_rejects_non_list_pain_points():
    HandoffBody.model_validate({})
    with pytest.raises(ValidationError) as caught:
        HandoffBody.model_validate({"pain_points": "nope"})
    assert _message(caught.value) == "pain_points must be a list"
    with pytest.raises(ValidationError) as caught:
        HandoffBody.model_validate({"qualification_questions": {}})
    assert _message(caught.value) == "qualification_questions must be a list"


def test_icp_import_requires_icp_id_and_valid_name():
    body = IcpImportBody.model_validate({"icp_id": "icp_1"})
    assert body.icp_id == "icp_1"
    with pytest.raises(ValidationError) as caught:
        IcpImportBody.model_validate({})
    assert _message(caught.value) == "icp_id required"
    with pytest.raises(ValidationError) as caught:
        IcpImportBody.model_validate({"icp_id": "icp_1", "name": "  "})
    assert _message(caught.value) == "name must be a non-empty string (1-200 chars)"


def test_validate_geography_and_filters_match_route_helpers():
    geography, err = validate_geography({"country": "bd"})
    assert err == ""
    assert geography["country"] == "BD"
    filters, err = validate_filters(None)
    assert err == ""
    assert filters["max_results"] == 40


def test_force_body_matches_bool_force_flag():
    assert ForceBody.model_validate({}).force_flag is False
    assert ForceBody.model_validate({"force": False}).force_flag is False
    assert ForceBody.model_validate({"force": "yes"}).force_flag is True
    assert ForceBody.model_validate({"force": 1, "extra": "ignored"}).force_flag is True


def test_dossier_body_reads_force_and_campaign_id():
    body = DossierBody.model_validate({})
    assert body.force_flag is False
    assert body.campaign_id_str == ""
    filled = DossierBody.model_validate({"force": True, "campaign_id": "camp_1"})
    assert filled.force_flag is True
    assert filled.campaign_id_str == "camp_1"


def test_icp_body_keeps_tolerant_optional_fields():
    parsed = IcpBody.model_validate(
        {
            "geographies": [{"country": "Bangladesh", "state": "Dhaka"}],
            "discovery_hints": {"industries": ["plumbing"], "max_results_per_campaign": 20},
            "target_industries": ["hvac"],
            "extra_from_atlas": True,
        }
    )
    assert parsed.geographies[0].country == "Bangladesh"
    assert parsed.target_industries == ["hvac"]
    empty = IcpBody.model_validate({})
    assert empty.geographies == []


def test_dossier_contact_and_snapshot_read_handoff_fields():
    contact = DossierContact.model_validate(
        {"phone": "+15125550100", "fullName": "Ada", "ignored": 1}
    )
    assert contact.phone == "+15125550100"
    assert contact.fullName == "Ada"
    snake = DossierContact.model_validate({"full_name": "Bea"})
    assert snake.full_name == "Bea"
    snapshot = DossierSnapshot.model_validate(
        {"qualification_questions": ["Budget?"], "other": True}
    )
    assert snapshot.qualification_questions == ["Budget?"]
    assert DossierSnapshot.model_validate({}).qualification_questions is None


def test_list_query_models_default_and_coerce_ints():
    campaigns = CampaignListQuery.model_validate({})
    assert campaigns.limit == 50
    bad = CampaignListQuery.model_validate({"limit": "nope"})
    assert bad.limit == 50
    businesses = BusinessListQuery.model_validate({"limit": "10", "offset": "2"})
    assert businesses.limit == 10
    assert businesses.offset == 2
    assert businesses.campaign_id == ""
