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

from neocortex.db.repos.campaigns import CampaignsRepo
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.session import Database
from neocortex.scout.geo import to_iso2
from neocortex.scout.schemas import IcpBody, IcpGeographyHint, store_campaign_niches

_DEFAULT_INDUSTRY = "Local Services"
_DEFAULT_MAX_RESULTS = 40
_MAX_RESULTS_CEILING = 200


def _geography_from_icp(icp_body: dict[str, Any] | IcpBody) -> dict[str, Any]:
    """Port of `geographyFromIcp` in lead-gen `icp-import.ts`."""
    parsed = icp_body if isinstance(icp_body, IcpBody) else IcpBody.model_validate(
        icp_body if isinstance(icp_body, dict) else {}
    )
    geos: list[IcpGeographyHint] = parsed.geographies
    country = "US"
    for g in geos:
        if g.country:
            raw = g.country
            # ICPs carry names like "Bangladesh"; campaigns store ISO-2.
            country = to_iso2(raw) or raw
            break
    states = list(dict.fromkeys(g.state for g in geos if g.state))
    cities = list(dict.fromkeys(g.city for g in geos if g.city))
    geography: dict[str, Any] = {"country": country, "states": states, "cities": cities}
    city_states = {g.city: g.state for g in geos if g.city and g.state}
    if city_states:
        geography["city_states"] = city_states
    return geography


def _industries_from_icp(icp_row: dict[str, Any]) -> list[str]:
    """Port of `industriesFromIcp` — merge discovery hints + target industries."""
    raw = icp_row.get("icp") if isinstance(icp_row.get("icp"), dict) else {}
    body = IcpBody.model_validate(raw)
    merged = [
        s.strip()
        for s in [*body.discovery_hints.industries, *body.target_industries]
        if s.strip()
    ]
    return list(dict.fromkeys(merged)) if merged else [_DEFAULT_INDUSTRY]


def _max_results_from_icp(
    icp_body: dict[str, Any] | IcpBody, override: int | None
) -> int:
    if override is not None:
        return max(1, min(int(override), _MAX_RESULTS_CEILING))
    parsed = icp_body if isinstance(icp_body, IcpBody) else IcpBody.model_validate(
        icp_body if isinstance(icp_body, dict) else {}
    )
    raw = parsed.discovery_hints.max_results_per_campaign
    if raw is not None:
        return min(raw, _MAX_RESULTS_CEILING)
    return _DEFAULT_MAX_RESULTS


def _description_from_icp(icp_row: dict[str, Any]) -> str:
    body = icp_row.get("icp") or {}
    if not isinstance(body, dict):
        body = {}
    parts = [icp_row.get("prompt") or ""]
    return "\n".join(p for p in parts if p)[:2000]


async def create_campaign_from_icp(
    env: Any,
    icp_id: str,
    *,
    name: str | None = None,
    industry: str | None = None,
    industries: list[str] | None = None,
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
    db = Database(env.DB)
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

    icp_raw = row.get("icp") if isinstance(row.get("icp"), dict) else {}
    icp_body = IcpBody.model_validate(icp_raw)
    icp_industries = _industries_from_icp(row)
    if industries:
        chosen = list(industries)
    else:
        chosen = [(industry or icp_industries[0])[:120]]
    title = (row.get("title") or "Atlas ICP").strip() or "Atlas ICP"
    name_industry = ", ".join(chosen) if len(chosen) > 1 else chosen[0]
    campaign_name = (name or f"{title} — {name_industry}")[:200]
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
    chosen_industry, campaign_filters = store_campaign_niches(chosen, campaign_filters)

    campaigns = CampaignsRepo(db)
    return await campaigns.create(
        name=campaign_name,
        description=campaign_description,
        industry=chosen_industry,
        geography=campaign_geography,
        filters=campaign_filters,
        atlas_icp_id=row["id"],
        atlas_icp_json=json.dumps(icp_raw),
        atlas_profile_id=row.get("profile_id") or "",
        autopilot_enabled=autopilot_enabled,
        autopilot_target_leads=autopilot_target_leads,
        autopilot_min_score=autopilot_min_score,
        created_by_user_id=created_by_user_id,
    )
