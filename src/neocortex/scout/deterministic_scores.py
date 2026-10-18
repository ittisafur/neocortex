"""Deterministic (no-AI) website scoring for Scout research.

Ported from `computeDeterministicScores`/`shouldAnalyzeWithAi` in
`scout-legacy/apps/api/src/services/deterministic-scores.ts` — same point
values, same clamp-to-`[0, 100]` rounding, same AI-gate thresholds.

Takes a `signals` dict shaped like `website_signals.extract_signals`'s
return value (snake_case keys).
"""

from __future__ import annotations

import math


def _clamp(n: float) -> int:
    # `Math.round` semantics (round-half-up), matching the TS source — see
    # `scoring.py::_js_round` for why this isn't Python's built-in `round`.
    # Every input to `_clamp` in this module is already an integer (plain
    # `+=`/`-=` of int literals), so the rounding mode can't actually
    # change behavior here, but this stays consistent with the rest of the
    # Scout port on principle.
    return max(0, min(100, math.floor(n + 0.5)))


def compute_deterministic_scores(signals: dict, ssl_enabled: bool) -> dict:
    """Port of `computeDeterministicScores`."""
    lead_capture = 40
    if signals.get("has_contact_form"):
        lead_capture += 25
    if signals.get("has_booking"):
        lead_capture += 25
    if signals.get("has_phone_cta"):
        lead_capture += 10
    if signals.get("has_email_cta"):
        lead_capture += 5
    if not signals.get("has_contact_form") and not signals.get("has_booking"):
        lead_capture -= 15

    conversion = 35
    if signals.get("has_contact_form") or signals.get("has_booking"):
        conversion += 20
    if signals.get("has_chat"):
        conversion += 10
    if signals.get("has_phone_cta"):
        conversion += 10
    if signals.get("has_online_payment"):
        conversion += 10
    if (
        not signals.get("has_contact_form")
        and not signals.get("has_booking")
        and signals.get("has_phone_cta")
    ):
        # phone-only funnel — opportunity exists
        conversion += 5

    technical = 40
    if ssl_enabled:
        technical += 25
    if signals.get("has_analytics"):
        technical += 15
    if len(signals.get("technology") or []) > 0:
        technical += 10
    if not ssl_enabled:
        technical -= 20

    mobile = 30
    if signals.get("has_viewport_meta"):
        mobile += 50
    else:
        mobile -= 10

    seo = 40
    if signals.get("website_title"):
        seo += 20
    if signals.get("meta_description"):
        seo += 20
    if len(signals.get("headings") or []) > 0:
        seo += 10

    return {
        "conversion_score": _clamp(conversion),
        "lead_capture_score": _clamp(lead_capture),
        "technical_score": _clamp(technical),
        "mobile_score": _clamp(mobile),
        "seo_score": _clamp(seo),
    }


def should_analyze_with_ai(scores: dict) -> bool:
    """Port of `shouldAnalyzeWithAi`: gate AI analysis spend to sites that
    look like sellable opportunities (weak capture/conversion/mobile)."""
    return (
        scores["lead_capture_score"] < 70
        or scores["conversion_score"] < 70
        or scores["mobile_score"] < 60
    )
