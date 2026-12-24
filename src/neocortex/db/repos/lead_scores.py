"""Repo for the `lead_scores` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the upsert + get paths in
`scout-legacy/apps/api/src/services/analysis.ts`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import delete, select, update

from neocortex.db.models import LeadScore
from neocortex.db.session import Database, row_to_dict
from neocortex.schemas import load_json_column

_EXPLANATION = TypeAdapter(Any)


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    mapped = dict(row)
    raw = mapped.pop("explanation_json", "[]")
    if not raw:
        mapped["explanation"] = []
        return mapped
    parsed = load_json_column(_EXPLANATION, raw, [])
    mapped["explanation"] = parsed
    return mapped


class LeadScoresRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        with self._db.session() as session:
            row = session.scalars(
                select(LeadScore).where(LeadScore.business_id == business_id)
            ).first()
            return _map_row(row_to_dict(row)) if row is not None else None

    async def delete_for_business(self, business_id: str) -> None:
        with self._db.session() as session:
            session.execute(
                delete(LeadScore).where(LeadScore.business_id == business_id)
            )

    async def upsert(
        self,
        business_id: str,
        *,
        overall_score: float,
        fit_score: float,
        need_score: float,
        timing_score: float,
        contactability_score: float,
        service_fit_score: float,
        confidence_score: float,
        explanation: list | None = None,
        model_version: str = "",
        scored_at: str = "",
    ) -> dict[str, Any]:
        now = scored_at or datetime.now(timezone.utc).isoformat()
        explanation_json = json.dumps(explanation or [])
        with self._db.session() as session:
            existing_id = session.scalars(
                select(LeadScore.id).where(LeadScore.business_id == business_id)
            ).first()
        values = {
            "overall_score": overall_score,
            "fit_score": fit_score,
            "need_score": need_score,
            "timing_score": timing_score,
            "contactability_score": contactability_score,
            "service_fit_score": service_fit_score,
            "confidence_score": confidence_score,
            "explanation_json": explanation_json,
            "model_version": model_version,
            "scored_at": now,
        }
        if existing_id:
            with self._db.session() as session:
                session.execute(
                    update(LeadScore)
                    .where(LeadScore.business_id == business_id)
                    .values(**values)
                )
        else:
            score_id = "score_" + uuid.uuid4().hex
            with self._db.session() as session:
                session.add(
                    LeadScore(id=score_id, business_id=business_id, **values)
                )
        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
