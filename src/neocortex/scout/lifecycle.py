"""Lifecycle rules shared by research, analysis and enrichment.

These stages re-run on leads that already progressed, so none of them may
move a lead backwards (e.g. enrichment turning `qualified` into
`contact_found`, or a re-research resetting `outreach_ready`).
"""

from __future__ import annotations

# `overall_score` at or above this counts as a qualified lead.
QUALIFY_THRESHOLD = 60

# Stages the scoring pipeline itself owns; anything else (outreach_ready,
# contacted, replied, won, ...) was set by a later step and is preserved.
_EARLY = frozenset({"", "discovered", "researching", "analyzing", "enriching"})
_PIPELINE = _EARLY | {"contact_found", "qualified"}


def after_research(current: str) -> str:
    current = (current or "").lower()
    return "discovered" if current in _EARLY else current


def after_analysis(previous: str, qualified: bool) -> str:
    previous = (previous or "").lower()
    if previous not in _PIPELINE:
        return previous
    if qualified:
        return "qualified"
    return "contact_found" if previous == "contact_found" else "discovered"


def after_enrichment(previous: str, has_contacts: bool) -> str:
    previous = (previous or "").lower()
    if previous in _EARLY or previous == "contact_found":
        return "contact_found" if has_contacts else "discovered"
    return previous
