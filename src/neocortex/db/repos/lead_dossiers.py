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

from pydantic import TypeAdapter
from sqlalchemy import select, update

from neocortex.db.models import LeadDossier
from neocortex.db.session import Database, row_to_dict
from neocortex.schemas import load_json_column

_ANY_LIST = TypeAdapter(list[Any])
_ANY_DICT = TypeAdapter(dict[str, Any])


def _parse_json_array(raw: Any) -> list[str]:
    value = load_json_column(_ANY_LIST, raw if raw not in (None, "") else "[]", [])
    return [str(v) for v in value] if isinstance(value, list) else []


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    value = load_json_column(_ANY_DICT, raw, {})
    return value if isinstance(value, dict) else {}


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
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(LeadDossier)
                .where(LeadDossier.business_id == business_id)
                .order_by(LeadDossier.updated_at.desc())
                .limit(1)
            ).first()
            return _map_row(row_to_dict(row)) if row is not None else None

    async def set_status(self, business_id: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(LeadDossier)
                .where(LeadDossier.business_id == business_id)
                .values(status=status or "draft", updated_at=now)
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
        with self._db.session() as session:
            existing_id = session.scalars(
                select(LeadDossier.id)
                .where(LeadDossier.business_id == business_id)
                .order_by(LeadDossier.updated_at.desc())
                .limit(1)
            ).first()
        talk_track_json = json.dumps(talk_track or [])
        gbp_gaps_json = json.dumps(gbp_gaps or [])
        pain_summary_json = json.dumps(pain_summary or [])
        opportunity_summary_json = json.dumps(opportunity_summary or [])
        contact_json = json.dumps(contact) if contact else ""
        icp_snapshot_json = json.dumps(icp_snapshot) if icp_snapshot else ""
        raw = (raw_json or "")[:8000]
        values = {
            "campaign_id": campaign_id or "",
            "status": status or "draft",
            "angle": angle or "",
            "call_opener": call_opener or "",
            "email_snippet": email_snippet or "",
            "talk_track_json": talk_track_json,
            "gbp_gaps_json": gbp_gaps_json,
            "pain_summary_json": pain_summary_json,
            "opportunity_summary_json": opportunity_summary_json,
            "contact_json": contact_json,
            "icp_id": icp_id or "",
            "icp_snapshot_json": icp_snapshot_json,
            "raw_json": raw,
            "updated_at": now,
        }

        if existing_id:
            with self._db.session() as session:
                session.execute(
                    update(LeadDossier)
                    .where(LeadDossier.id == existing_id)
                    .values(**values)
                )
        else:
            dossier_id = "dos_" + uuid.uuid4().hex
            with self._db.session() as session:
                session.add(
                    LeadDossier(
                        id=dossier_id,
                        business_id=business_id,
                        created_at=now,
                        **values,
                    )
                )

        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
