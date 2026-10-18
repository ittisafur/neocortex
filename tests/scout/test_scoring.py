"""Port of `scoring.test.ts`
(`scout-legacy/apps/api/src/services/`), plus a dedicated test for
`SCORE_WEIGHTS` summing to 1.0 (requested explicitly — the module itself
already asserts this at import time, this test documents it)."""

from __future__ import annotations

from neocortex.scout.scoring import SCORE_WEIGHTS, compute_transparent_score


def test_score_weights_sum_to_one():
    assert abs(sum(SCORE_WEIGHTS.values()) - 1.0) < 1e-9


def test_produces_overall_from_weighted_components():
    score = compute_transparent_score(
        industry="HVAC",
        has_phone=True,
        has_website=True,
        signals={
            "website_title": "Test",
            "meta_description": "",
            "headings": [],
            "has_contact_form": False,
            "has_booking": False,
            "has_chat": False,
            "has_online_payment": False,
            "has_analytics": False,
            "has_social_links": False,
            "has_phone_cta": True,
            "has_email_cta": False,
            "has_google_profile": False,
            "has_viewport_meta": True,
            "technology": [],
            "evidence": ["phone CTA on /"],
        },
        scores={
            "conversion_score": 45,
            "lead_capture_score": 40,
            "technical_score": 60,
            "mobile_score": 80,
            "seo_score": 55,
        },
        opportunity_count=2,
        avg_opportunity_confidence=0.8,
    )
    assert score["overall"] > 40
    assert len(score["explanation"]) > 0
