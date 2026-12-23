"""Repo for the `lead_dossiers` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from `DossierService.getByBusiness` / write path in
`scout-legacy/apps/api/src/services/dossier.ts`. Prefers an `icp_id` FK
column (atlas ICP) plus an audit `icp_snapshot_json`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


def _parse_json_array(raw: Any) -> list[str]:
    try:
        value = json.loads(raw or "[]")
        return [str(v) for v in value] if isinstance(value, list) else []
    except (TypeError, ValueError):
        return []


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    mapped = dict(row)
    mapped["talk_track"] = _parse_json_array(mapped.pop("talk_track_json", "[]"))
    mapped["gbp_gaps"] = _parse_json_array(mapped.pop("gbp_gaps_json", "[]"))
    mapped["pain_summary"] = _parse_json_array(mapped.pop("pain_summary_json", "[]"))
    mapped["opportunity_summary"] = _parse_json_array(
        mapped.pop("opportunity_summary_json", "[]")
    )
    mapped["contact"] = _parse_json_obj(mapped.pop("contact_json", ""))
    mapped["icp_snapshot"] = _parse_json_obj(mapped.pop("icp_snapshot_json", ""))
    mapped.pop("raw_json", None)
    return mapped


class LeadDossiersRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        row = await self._db.first(
            "SELECT * FROM lead_dossiers WHERE business_id = ? ORDER BY updated_at DESC LIMIT 1",
            business_id,
        )
        return _map_row(row) if row else None

    async def set_status(self, business_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._db.run(
            "UPDATE lead_dossiers SET status = ?, updated_at = ? WHERE business_id = ?",
            status or "draft",
            now,
            business_id,
        )

    async def upsert(
        self,
        business_id: str,
        *,
        campaign_id: str = "",
        status: str = "draft",
        angle: str = "",
        call_opener: str = "",
        email_snippet: str = "",
        talk_track: list[str] | None = None,
        gbp_gaps: list[str] | None = None,
        pain_summary: list[str] | None = None,
        opportunity_summary: list[str] | None = None,
        contact: dict[str, Any] | None = None,
        icp_id: str = "",
        icp_snapshot: dict[str, Any] | None = None,
        raw_json: str = "",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        existing = await self._db.first(
            "SELECT id FROM lead_dossiers WHERE business_id = ? ORDER BY updated_at DESC LIMIT 1",
            business_id,
        )
        talk_track_json = json.dumps(talk_track or [])
        gbp_gaps_json = json.dumps(gbp_gaps or [])
        pain_summary_json = json.dumps(pain_summary or [])
        opportunity_summary_json = json.dumps(opportunity_summary or [])
        contact_json = json.dumps(contact) if contact else ""
        icp_snapshot_json = json.dumps(icp_snapshot) if icp_snapshot else ""
        raw = (raw_json or "")[:8000]

        if existing:
            dossier_id = existing["id"]
            await self._db.run(
                """
                UPDATE lead_dossiers SET
                    campaign_id = ?, status = ?, angle = ?, call_opener = ?,
                    email_snippet = ?, talk_track_json = ?, gbp_gaps_json = ?,
                    pain_summary_json = ?, opportunity_summary_json = ?,
                    contact_json = ?, icp_id = ?, icp_snapshot_json = ?,
                    raw_json = ?, updated_at = ?
                WHERE id = ?
                """,
                campaign_id or "",
                status or "draft",
                angle or "",
                call_opener or "",
                email_snippet or "",
                talk_track_json,
                gbp_gaps_json,
                pain_summary_json,
                opportunity_summary_json,
                contact_json,
                icp_id or "",
                icp_snapshot_json,
                raw,
                now,
                dossier_id,
            )
        else:
            dossier_id = "dos_" + uuid.uuid4().hex
            await self._db.run(
                """
                INSERT INTO lead_dossiers (
                    id, business_id, campaign_id, status, angle, call_opener,
                    email_snippet, talk_track_json, gbp_gaps_json,
                    pain_summary_json, opportunity_summary_json, contact_json,
                    icp_id, icp_snapshot_json, raw_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                dossier_id,
                business_id,
                campaign_id or "",
                status or "draft",
                angle or "",
                call_opener or "",
                email_snippet or "",
                talk_track_json,
                gbp_gaps_json,
                pain_summary_json,
                opportunity_summary_json,
                contact_json,
                icp_id or "",
                icp_snapshot_json,
                raw,
                now,
                now,
            )

        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
