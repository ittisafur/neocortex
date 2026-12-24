"""Repo for the `lead_briefs` table. See `infra/migrations/0018_lead_briefs.sql`.

One brief per business. List-filter fields (`verdict`, `verdict_score`,
`service_keys`) are real columns; the rest of the brief is JSON TEXT.
Writes of a finished brief are a single UPDATE so two overlapping runs
cannot leave a half-written row: the later `run_token` wins, and a stale
token writes nothing.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from neocortex.db.models import LeadBrief
from neocortex.db.session import Database, row_to_dict
from neocortex.schemas import load_json_column

_ANY_LIST = TypeAdapter(list[Any])
_ANY_DICT = TypeAdapter(dict[str, Any])

# A run that has not finished by then has crashed; the next one may take over.
RUN_LEASE = timedelta(minutes=10)

SERVICE_KEYS = (
    "website",
    "seo",
    "google_profile",
    "reviews",
    "booking",
    "lead_capture",
    "chatbot",
    "automation",
    "crm",
    "voice_agent",
)


def encode_service_keys(services: list[Any] | None) -> str:
    """`,website,seo,` so `LIKE '%,seo,%'` cannot match a longer key."""
    keys: list[str] = []
    for item in services or []:
        key = ""
        if isinstance(item, dict):
            key = str(item.get("key") or "").strip()
        elif isinstance(item, str):
            key = item.strip()
        if key and key not in keys:
            keys.append(key)
    if not keys:
        return ""
    return "," + ",".join(keys) + ","


def _parse_json_list(raw: Any) -> list[Any]:
    value = load_json_column(_ANY_LIST, raw if raw not in (None, "") else "[]", [])
    return value if isinstance(value, list) else []


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    value = load_json_column(_ANY_DICT, raw, {})
    return value if isinstance(value, dict) else {}


def map_brief_row(row: dict[str, Any]) -> dict[str, Any]:
    pitch_raw = row.get("pitch_json") or ""
    pitch = _parse_json_obj(pitch_raw) if pitch_raw else None
    if pitch == {}:
        pitch = None
    return {
        "id": row.get("id") or "",
        "business_id": row.get("business_id") or "",
        "status": row.get("status") or "",
        "verdict": row.get("verdict") or "",
        "verdict_score": int(row.get("verdict_score") or 0),
        "headline": row.get("headline") or "",
        "analysis": _parse_json_obj(row.get("analysis_json")),
        "qualification": _parse_json_obj(row.get("qualification_json")),
        "services": _parse_json_list(row.get("services_json")),
        "angles": _parse_json_list(row.get("angles_json")),
        "pitch": pitch,
        "facts": _parse_json_obj(row.get("facts_json")),
        "models": _parse_json_obj(row.get("models_json")),
        "input_hash": row.get("input_hash") or "",
        "error": row.get("error") or "",
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def list_service_summaries(services: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in services or []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "key": str(item.get("key") or ""),
                "label": str(item.get("label") or ""),
                "reason": str(item.get("reason") or ""),
                "offered": bool(item.get("offered")),
            }
        )
    return out


class LeadBriefsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(LeadBrief).where(LeadBrief.business_id == business_id)
            ).first()
            return map_brief_row(row_to_dict(row)) if row is not None else None

    async def mark_stale(self, business_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.execute(
                update(LeadBrief)
                .where(
                    LeadBrief.business_id == business_id,
                    LeadBrief.status == "ready",
                )
                .values(status="stale", updated_at=now)
            )

    async def claim_run(self, business_id: str) -> str:
        """Lock this lead for one brief or pitch. Returns "" while another run holds it.

        A finished run clears the lock; a crashed one frees it after `RUN_LEASE`.
        """
        token = uuid.uuid4().hex
        moment = datetime.now(timezone.utc)
        now = moment.isoformat()
        take = (
            update(LeadBrief)
            .where(
                LeadBrief.business_id == business_id,
                or_(
                    LeadBrief.run_token == "",
                    LeadBrief.updated_at < (moment - RUN_LEASE).isoformat(),
                ),
            )
            .values(run_token=token, updated_at=now)
        )
        with self._db.session() as session:
            if int(session.execute(take).rowcount or 0):
                return token
            if session.scalars(
                select(LeadBrief.id).where(LeadBrief.business_id == business_id)
            ).first():
                return ""
            try:
                session.add(
                    LeadBrief(
                        id="brf_" + uuid.uuid4().hex,
                        business_id=business_id,
                        status="",
                        verdict="",
                        verdict_score=0,
                        headline="",
                        service_keys="",
                        analysis_json="{}",
                        qualification_json="{}",
                        services_json="[]",
                        angles_json="[]",
                        pitch_json="",
                        facts_json="{}",
                        models_json="{}",
                        input_hash="",
                        error="",
                        run_token=token,
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
            except IntegrityError:
                session.rollback()
                return ""
        return token

    async def release_run(self, business_id: str, run_token: str) -> None:
        """Free the lock without changing the brief."""
        with self._db.session() as session:
            session.execute(
                update(LeadBrief)
                .where(LeadBrief.business_id == business_id, LeadBrief.run_token == run_token)
                .values(run_token="")
            )

    async def save_if_current(
        self,
        business_id: str,
        run_token: str,
        brief: dict[str, Any],
        *,
        status: str,
        error: str = "",
    ) -> dict[str, Any] | None:
        """Write a complete brief only when `run_token` is still the current claim."""
        now = datetime.now(timezone.utc).isoformat()
        services = brief.get("services") if isinstance(brief.get("services"), list) else []
        pitch = brief.get("pitch")
        values = {
            "status": status or "",
            "verdict": str(brief.get("verdict") or ""),
            "verdict_score": int(brief.get("verdict_score") or 0),
            "headline": str(brief.get("headline") or ""),
            "service_keys": encode_service_keys(services),
            "analysis_json": json.dumps(brief.get("analysis") or {}),
            "qualification_json": json.dumps(brief.get("qualification") or {}),
            "services_json": json.dumps(services),
            "angles_json": json.dumps(brief.get("angles") or []),
            "pitch_json": json.dumps(pitch) if isinstance(pitch, dict) else "",
            "facts_json": json.dumps(brief.get("facts") or {}),
            "models_json": json.dumps(brief.get("models") or {}),
            "input_hash": str(brief.get("input_hash") or ""),
            "error": error or "",
            "run_token": "",
            "updated_at": now,
        }
        with self._db.session() as session:
            result = session.execute(
                update(LeadBrief)
                .where(
                    LeadBrief.business_id == business_id,
                    LeadBrief.run_token == (run_token or ""),
                )
                .values(**values)
            )
            if int(result.rowcount or 0) == 0:
                return None
        return await self.get_by_business_id(business_id)

    async def save_pitch_if_current(
        self,
        business_id: str,
        run_token: str,
        pitch: dict[str, Any] | None,
        *,
        models: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        values: dict[str, Any] = {
            "pitch_json": json.dumps(pitch) if isinstance(pitch, dict) else "",
            "run_token": "",
            "updated_at": now,
        }
        if models is not None:
            values["models_json"] = json.dumps(models)
        with self._db.session() as session:
            result = session.execute(
                update(LeadBrief)
                .where(
                    LeadBrief.business_id == business_id,
                    LeadBrief.run_token == (run_token or ""),
                )
                .values(**values)
            )
            if int(result.rowcount or 0) == 0:
                return None
        return await self.get_by_business_id(business_id)
