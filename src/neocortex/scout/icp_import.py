"""Create a Scout campaign from a local Atlas ICP row.

Replaces lead-gen's HTTP `atlas-client` + `IcpImportService.importApprovedIcp`
path: the ICP lives in the same D1 (`IcpsRepo`) instead of a remote Atlas
Worker. Deliberately creates **one** campaign (caller picks industry via
override, or we take the first mapped industry) — the TS loop that spun
one campaign per industry is not ported here; callers that want multiple
industries can call this once per industry with `industry=` overrides.
"""

from __future__ import annotations

import json
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.scout.geo import to_iso2

_DEFAULT_INDUSTRY = "Local Services"
_DEFAULT_MAX_RESULTS = 40
_MAX_RESULTS_CEILING = 200


def _geography_from_icp(icp_body: dict[str, Any]) -> dict[str, Any]:
    """Port of `geographyFromIcp` in lead-gen `icp-import.ts`."""
    geos = icp_body.get("geographies") or []
    if not isinstance(geos, list):
        geos = []
    country = "US"
    for g in geos:
        if isinstance(g, dict) and g.get("country"):
            raw = str(g["country"])
            # ICPs carry names like "Bangladesh"; campaigns store ISO-2.
            country = to_iso2(raw) or raw
            break
    states = list(
        dict.fromkeys(
            str(g["state"])
            for g in geos
            if isinstance(g, dict) and g.get("state")
        )
    )
    cities = list(
        dict.fromkeys(
            str(g["city"])
            for g in geos
            if isinstance(g, dict) and g.get("city")
        )
    )
    geography: dict[str, Any] = {"country": country, "states": states, "cities": cities}
    city_states = {
        str(g["city"]): str(g["state"])
        for g in geos
        if isinstance(g, dict) and g.get("city") and g.get("state")
    }
    if city_states:
        geography["city_states"] = city_states
    return geography


def _industries_from_icp(icp_row: dict[str, Any]) -> list[str]:
    """Port of `industriesFromIcp` — merge discovery hints + target industries."""
    body = icp_row.get("icp") or {}
    if not isinstance(body, dict):
        body = {}
    hints = body.get("discovery_hints") or {}
    if not isinstance(hints, dict):
        hints = {}
    hint_industries = hints.get("industries") or []
    targets = body.get("target_industries") or []
    if not isinstance(hint_industries, list):
        hint_industries = []
    if not isinstance(targets, list):
        targets = []
    merged = [
        s.strip()
        for s in [*hint_industries, *targets]
        if isinstance(s, str) and s.strip()
    ]
    return list(dict.fromkeys(merged)) if merged else [_DEFAULT_INDUSTRY]


def _max_results_from_icp(icp_body: dict[str, Any], override: int | None) -> int:
    if override is not None:
        return max(1, min(int(override), _MAX_RESULTS_CEILING))
    hints = icp_body.get("discovery_hints") or {}
    if isinstance(hints, dict):
        raw = hints.get("max_results_per_campaign")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            return min(raw, _MAX_RESULTS_CEILING)
    return _DEFAULT_MAX_RESULTS


def _description_from_icp(icp_row: dict[str, Any]) -> str:
    body = icp_row.get("icp") or {}
    if not isinstance(body, dict):
        body = {}
    parts = [icp_row.get("prompt") or ""]
    pains = body.get("pain_hypotheses") or []
    if isinstance(pains, list) and pains:
        sliced = [str(p) for p in pains[:3] if p]
        if sliced:
            parts.append(f"Pains: {'; '.join(sliced)}")
    return "\n".join(p for p in parts if p)[:2000]


async def create_campaign_from_icp(
    env: Any,
    icp_id: str,
    *,
    name: str | None = None,
    industry: str | None = None,
    description: str | None = None,
    geography: dict[str, Any] | None = None,
    filters: dict[str, Any] | None = None,
    max_results: int | None = None,
    allow_draft: bool = False,
    autopilot_enabled: bool = False,
    autopilot_target_leads: int = 40,
    autopilot_min_score: float = 0.55,
    created_by_user_id: str = "",
    **_extra: Any,
) -> dict[str, Any]:
    """Load an ICP from D1 and create one Scout campaign linked to it.

    Requires `status == "approved"` unless `allow_draft=True` (draft only).
    Raises `ValueError` on missing ICP or disallowed status.
    """
    db = D1(env.DB)
    icps = IcpsRepo(db)
    row = await icps.get(icp_id)
    if row is None:
        raise ValueError("ICP not found")

    status = row.get("status") or ""
    if status == "approved":
        pass
    elif status == "draft" and allow_draft:
        pass
    else:
        raise ValueError("Only approved ICPs can be imported (pass allow_draft=True for drafts)")

    icp_body = row.get("icp") if isinstance(row.get("icp"), dict) else {}
    industries = _industries_from_icp(row)
    chosen_industry = (industry or industries[0])[:120]
    title = (row.get("title") or "Atlas ICP").strip() or "Atlas ICP"
    campaign_name = (name or f"{title} — {chosen_industry}")[:200]
    campaign_description = (
        description if description is not None else _description_from_icp(row)
    )[:2000]
    campaign_geography = geography if geography is not None else _geography_from_icp(icp_body)
    resolved_max = _max_results_from_icp(icp_body, max_results)
    campaign_filters = (
        filters
        if filters is not None
        else {
            "target_decision_makers": [],
            "target_services": [],
            "max_results": resolved_max,
        }
    )

    campaigns = CampaignsRepo(db)
    return await campaigns.create(
        name=campaign_name,
        description=campaign_description,
        industry=chosen_industry,
        geography=campaign_geography,
        filters=campaign_filters,
        atlas_icp_id=row["id"],
        atlas_icp_json=json.dumps(icp_body),
        atlas_profile_id=row.get("profile_id") or "",
        autopilot_enabled=autopilot_enabled,
        autopilot_target_leads=autopilot_target_leads,
        autopilot_min_score=autopilot_min_score,
        created_by_user_id=created_by_user_id,
    )
