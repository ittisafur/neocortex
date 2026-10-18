"""Transparent (explainable) lead scoring for Scout.

Ported from `computeTransparentScore`/`SCORE_WEIGHTS` in
`scout-legacy/apps/api/src/services/scoring.ts` and
`scout-legacy/packages/shared/src/constants/index.ts` — same point
values, same weighting, same explanation-item logic.

Uses a JS-`Math.round`-equivalent helper (round-half-up, matching the TS
original) rather than Python's built-in `round` (round-half-to-even), since
the TS source leans on `Math.round` at several `*0.35`/`*0.25`/`*25`
midpoint-prone multiplications and this port needs to reproduce the exact
same integer outputs, not just "close enough" ones.
"""

from __future__ import annotations

import math

SCORE_WEIGHTS = {
    "fit": 0.25,
    "need": 0.25,
    "service_fit": 0.2,
    "contactability": 0.15,
    "timing": 0.1,
    "confidence": 0.05,
}

assert abs(sum(SCORE_WEIGHTS.values()) - 1.0) < 1e-9, "SCORE_WEIGHTS must sum to 1.0"


def _js_round(n: float) -> int:
    """`Math.round` semantics (round-half-up, including negatives rounding
    towards +Infinity: `Math.round(-2.5) === -2`), not Python's
    round-half-to-even."""
    return math.floor(n + 0.5)


def _clamp(n: float) -> int:
    return max(0, min(100, _js_round(n)))


def compute_transparent_score(
    *,
    industry: str,
    has_phone: bool,
    has_website: bool,
    signals: dict | None,
    scores: dict | None,
    opportunity_count: int,
    avg_opportunity_confidence: float,
) -> dict:
    """Port of `computeTransparentScore`.

    `signals`/`scores` being `None` means "not available yet" — the one
    place in this module where `None` as an *input parameter* is fine
    (it's never something stored in D1 directly by this function; it's the
    caller's job to pass `None` vs. a dict here based on what's been
    researched so far, same as the TS `| null` fields on the input object).
    """
    explanation: list[dict] = []

    fit = 50
    if industry:
        fit += 30
        explanation.append({"label": "ICP industry present", "delta": 18})
    if has_website:
        fit += 15
        explanation.append({"label": "Website exists", "delta": 10})
    fit = _clamp(fit)

    need = 40
    if scores:
        need += _js_round((100 - scores["lead_capture_score"]) * 0.35)
        need += _js_round((100 - scores["conversion_score"]) * 0.25)
        if not (signals and signals.get("has_booking")):
            need += 10
            explanation.append({"label": "No online booking", "delta": 12})
        if not (signals and signals.get("has_contact_form")):
            need += 8
            explanation.append({"label": "Weak lead capture", "delta": 10})
    need = _clamp(need)
    if scores and scores["lead_capture_score"] < 60:
        explanation.append({"label": "Website opportunity", "delta": 15})

    service_fit = 45
    service_fit += min(40, opportunity_count * 12)
    if signals and not signals.get("has_chat"):
        service_fit += 5
    service_fit = _clamp(service_fit)
    if opportunity_count > 0:
        explanation.append({"label": "Service opportunities detected", "delta": 14})

    contactability = 20
    if has_website:
        contactability += 25
    if has_phone:
        contactability += 35
        explanation.append({"label": "Phone available", "delta": 12})
    if signals and signals.get("has_email_cta"):
        contactability += 15
    contactability = _clamp(contactability)

    timing = 50
    if scores and scores["technical_score"] < 55:
        timing += 15
    if signals and not signals.get("has_analytics"):
        timing += 10
    timing = _clamp(timing)

    confidence = 40
    if signals:
        confidence += 20
    if scores:
        confidence += 15
    confidence += _js_round(avg_opportunity_confidence * 25)
    evidence_len = len(signals.get("evidence") or []) if signals else 0
    if evidence_len < 2:
        confidence -= 10
        explanation.append({"label": "Low evidence confidence", "delta": -5})
    confidence = _clamp(confidence)

    overall = _clamp(
        SCORE_WEIGHTS["fit"] * fit
        + SCORE_WEIGHTS["need"] * need
        + SCORE_WEIGHTS["service_fit"] * service_fit
        + SCORE_WEIGHTS["contactability"] * contactability
        + SCORE_WEIGHTS["timing"] * timing
        + SCORE_WEIGHTS["confidence"] * confidence
    )

    return {
        "overall": overall,
        "fit": fit,
        "need": need,
        "service_fit": service_fit,
        "contactability": contactability,
        "timing": timing,
        "confidence": confidence,
        "explanation": explanation,
    }
