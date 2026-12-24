"""Lifecycle rules shared by research, analysis and enrichment.

These stages re-run on leads that already progressed, so none of them may
move a lead backwards (e.g. enrichment turning `qualified` into
`contact_found`, or a re-research resetting `outreach_ready`).
"""

from __future__ import annotations

# `overall_score` at or above this counts as a qualified lead.
QUALIFY_THRESHOLD = 60

# One definition of "qualified" for insights and campaign stats.
# Never `contact_found`, never the old numeric score.
QUALIFIED_STAGES = (
    "qualified",
    "outreach_ready",
    "contacted",
    "replied",
    "meeting_booked",
    "won",
)


def is_qualified_stage(status: str | None) -> bool:
    """True when the lead's stage counts as qualified for the whole app."""
    return (status or "").strip().lower() in QUALIFIED_STAGES

# A person already acted; never undo those.
ACTED = frozenset({"contacted", "replied", "meeting_booked", "won"})

# Stages the scoring pipeline itself owns. outreach_ready is a note, not a
# person's action, so a later score can take it back. contacted/replied/won stay.
_EARLY = frozenset({"", "discovered", "researching", "analyzing", "enriching"})
_PIPELINE = _EARLY | {"contact_found", "qualified", "outreach_ready"}


def after_research(current: str) -> str:
    current = (current or "").lower()
    return "discovered" if current in _EARLY else current


def after_analysis(previous: str, qualified: bool) -> str:
    previous = (previous or "").lower()
    if previous in ACTED or previous not in _PIPELINE:
        return previous
    if qualified:
        return "outreach_ready" if previous == "outreach_ready" else "qualified"
    return "contact_found" if previous == "contact_found" else "discovered"


def after_brief(previous: str, verdict: str) -> str:
    """After a brief: only `strong` auto-qualifies. Acted leads stay put."""
    return after_analysis(previous, (verdict or "") == "strong")


def after_enrichment(previous: str, has_contacts: bool) -> str:
    previous = (previous or "").lower()
    if previous in _EARLY or previous == "contact_found":
        return "contact_found" if has_contacts else "discovered"
    return previous
