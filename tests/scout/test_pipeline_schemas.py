"""Boundary models for the Scout pipeline."""

from __future__ import annotations

import pytest

from neocortex.scout.enrichment.schemas import (
    HunterEnvelope,
    MillionVerifierResponse,
    PdlSearchResponse,
    ZeroBounceResponse,
    parse_foursquare,
    parse_treg,
)
from neocortex.scout.pipeline_schemas import (
    AnalysisLlmOutput,
    BusinessWorkflowPayload,
    DiscoveryWorkflowPayload,
    DossierLlmOutput,
    FirecrawlScrapeResponse,
    GooglePlace,
    GooglePlacesSearchResponse,
    load_json_list,
    load_json_object,
    load_signals,
    validate_analysis,
)
from neocortex.scout.providers.google_places import GooglePlacesProvider


def test_validate_analysis_accepts_alias_keys_and_drops_bad_items():
    parsed = validate_analysis(
        {
            "Summary": "Looks thin",
            "Observations": [
                {"text": "No form", "confidence": 1.4},
                "skip",
                {"statement": ""},
            ],
            "painPoints": [{"title": "No booking", "confidence": "x"}],
            "opps": [
                {
                    "serviceCategory": "booking",
                    "title": "Add booking",
                    "confidence": 0.2,
                },
                {"title": ""},
            ],
            "icp_fit": {"score": 120, "disqualified": True, "reason": " franchise "},
        }
    )
    assert parsed is not None
    assert parsed["summary"] == "Looks thin"
    assert parsed["observations"] == [
        {"statement": "No form", "evidence": "", "confidence": 1.0}
    ]
    assert parsed["pain_points"][0]["title"] == "No booking"
    assert parsed["pain_points"][0]["confidence"] == 0.0
    assert parsed["opportunities"][0]["service_category"] == "BOOKING"
    assert parsed["icp_fit"]["score"] == 100.0
    assert parsed["icp_fit"]["disqualified"] is True
    assert parsed["icp_fit"]["reason"] == "franchise"


def test_validate_analysis_rejects_missing_summary_the_same_way():
    assert validate_analysis({"observations": []}) is None
    assert validate_analysis("not a dict") is None
    assert validate_analysis({"summary": "   "}) is None


def test_validate_analysis_drops_invalid_icp_fit():
    parsed = validate_analysis(
        {"summary": "ok", "icp_fit": {"score": True, "reason": "x"}}
    )
    assert parsed is not None
    assert parsed["icp_fit"] is None


def test_validate_analysis_skips_untitled_item_with_huge_confidence():
    parsed = validate_analysis(
        {
            "summary": "ok",
            "pain_points": [{"title": "", "confidence": 10**400}],
            "observations": [{"statement": "", "confidence": 10**400}],
            "opportunities": [{"title": "", "confidence": 10**400}],
        }
    )
    assert parsed is not None
    assert parsed["pain_points"] == []
    assert parsed["observations"] == []
    assert parsed["opportunities"] == []


def test_validate_analysis_huge_icp_score_still_raises():
    with pytest.raises(OverflowError):
        validate_analysis({"summary": "ok", "icp_fit": {"score": 10**400}})


def test_json_columns_fall_back_like_today():
    assert load_signals("{") == {}
    assert load_signals('{"detector_version": 2}')["detector_version"] == 2
    assert load_signals('{"has_booking": true, "extra": 1}')["has_booking"] is True
    assert load_signals('{"has_booking": true, "extra": 1}')["extra"] == 1
    assert load_json_list("nope") == []
    assert load_json_list('["a"]') == ["a"]
    assert load_json_object("") == {}
    assert load_json_object('{"a": 1}')["a"] == 1
    assert load_json_object('{"disqualifiers": ["x"]}')["disqualifiers"] == ["x"]


def test_boundary_models_type_their_fields():
    from typing import Any

    from neocortex.scout.enrichment.schemas import (
        EnrichmentInput,
        HunterData,
        PdlPerson,
        ZeroBounceResponse,
    )
    from neocortex.scout.pipeline_schemas import (
        FirecrawlPageData,
        GooglePlace,
        SignalsColumn,
    )

    for model in (
        GooglePlace,
        FirecrawlPageData,
        SignalsColumn,
        HunterData,
        PdlPerson,
        ZeroBounceResponse,
        EnrichmentInput,
    ):
        typed = [
            field.annotation
            for field in model.model_fields.values()
            if field.annotation is not Any
        ]
        assert typed, model.__name__
    place = GooglePlace.model_validate(
        {"id": "p", "displayName": {"text": "N"}, "rating": "n/a"}
    )
    assert place.rating == 0
    hunter = HunterData.model_validate({"email": 1, "emails": "nope"})
    assert hunter.email == ""
    signals = load_signals('{"has_booking": true, "website_title": 3}')
    assert signals["has_booking"] is True
    assert signals["website_title"] == ""


def test_provider_envelopes_ignore_unknown_fields():
    search = GooglePlacesSearchResponse.model_validate(
        {"places": [{"id": "p1"}], "nextPageToken": "n", "extra": 1}
    )
    assert search.places[0]["id"] == "p1"
    assert search.nextPageToken == "n"
    place = GooglePlace.model_validate({"id": "p1", "displayName": {"text": "Acme"}})
    assert place.id == "p1"
    firecrawl = FirecrawlScrapeResponse.model_validate(
        {"success": True, "data": {"html": "<p>x</p>"}}
    )
    assert firecrawl.data["html"] == "<p>x</p>"
    hunter = HunterEnvelope.model_validate({"data": {"email": "a@b.c"}, "meta": {}})
    assert hunter.data["email"] == "a@b.c"
    assert parse_foursquare(["nope"]).results == []
    assert parse_treg({"output": {"email": "a@b.c"}}).output["email"] == "a@b.c"
    ZeroBounceResponse.model_validate({"status": "valid", "error": ""})
    MillionVerifierResponse.model_validate({"result": "ok"})
    PdlSearchResponse.model_validate({"data": []})
    DossierLlmOutput.model_validate({"angle": "x", "talk_track": ["a"]})
    AnalysisLlmOutput.model_validate({"summary": "ok"})


@pytest.mark.parametrize("token", [123, ["x"], True, None])
def test_google_search_keeps_odd_next_page_token(token):
    parsed = GooglePlacesSearchResponse.model_validate(
        {"places": [{"id": "p", "displayName": {"text": "N"}}], "nextPageToken": token}
    )
    assert parsed.nextPageToken == token
    assert parsed.places[0]["id"] == "p"


def test_google_search_response_keeps_non_list_places():
    parsed = GooglePlacesSearchResponse.model_validate({"places": "bad"})
    assert parsed.places == "bad"


@pytest.mark.asyncio
async def test_google_search_non_object_body_still_attribute_errors(monkeypatch):
    class _Res:
        status = 200

        async def json(self):
            return ["not", "an", "object"]

        async def text(self):
            return ""

    async def fake_fetch(*_a, **_k):
        return _Res()

    monkeypatch.setattr("neocortex.scout.providers.google_places.fetch", fake_fetch)
    provider = GooglePlacesProvider("k")
    with pytest.raises(AttributeError):
        await provider.search_businesses(
            industry="hvac",
            geography={"country": "US"},
            max_results=1,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [123, ["x"], True, None])
async def test_google_search_odd_token_keeps_paid_places(monkeypatch, token):
    class _Res:
        status = 200

        async def json(self):
            return {
                "places": [{"id": "p", "displayName": {"text": "N"}}],
                "nextPageToken": token,
            }

        async def text(self):
            return ""

    async def fake_fetch(*_a, **_k):
        return _Res()

    monkeypatch.setattr("neocortex.scout.providers.google_places.fetch", fake_fetch)
    provider = GooglePlacesProvider("k")
    results = await provider.search_businesses(
        industry="hvac",
        geography={"country": "US"},
        max_results=1,
    )
    assert len(results) == 1
    assert results[0]["name"] == "N"


def test_discovery_payload_defaults_and_keeps_campaign():
    payload = DiscoveryWorkflowPayload.model_validate({"campaign_id": "c1"})
    assert payload.campaign_id == "c1"
    assert payload.job_id == ""
    assert payload.max_results == 0
    payload = DiscoveryWorkflowPayload.model_validate(
        {"campaign_id": "c1", "job_id": "j", "max_results": 2}
    )
    assert payload.max_results == 2
    empty = DiscoveryWorkflowPayload.model_validate({})
    assert empty.campaign_id == ""


def test_business_payload_defaults_force_and_campaign():
    payload = BusinessWorkflowPayload.model_validate({"business_id": "b1"})
    assert payload.business_id == "b1"
    assert payload.force is False
    assert payload.campaign_id == ""
    payload = BusinessWorkflowPayload.model_validate(
        {"business_id": "b1", "force": True, "campaign_id": "c1"}
    )
    assert payload.force is True
    assert payload.campaign_id == "c1"
