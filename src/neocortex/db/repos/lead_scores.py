"""Repo for the `lead_scores` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from the upsert + get paths in
`scout-legacy/apps/api/src/services/analysis.ts`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


def _map_row(row: dict[str, Any]) -> dict[str, Any]:
    mapped = dict(row)
    raw = mapped.pop("explanation_json", "[]")
    try:
        mapped["explanation"] = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        mapped["explanation"] = []
    return mapped


class LeadScoresRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def get_by_business_id(self, business_id: str) -> dict[str, Any] | None:
        row = await self._db.first(
            "SELECT * FROM lead_scores WHERE business_id = ?", business_id
        )
        return _map_row(row) if row else None

    async def delete_for_business(self, business_id: str) -> None:
        await self._db.run("DELETE FROM lead_scores WHERE business_id = ?", business_id)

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
        existing = await self._db.first(
            "SELECT id FROM lead_scores WHERE business_id = ?", business_id
        )
        if existing:
            await self._db.run(
                """
                UPDATE lead_scores SET
                    overall_score = ?, fit_score = ?, need_score = ?,
                    timing_score = ?, contactability_score = ?,
                    service_fit_score = ?, confidence_score = ?,
                    explanation_json = ?, model_version = ?, scored_at = ?
                WHERE business_id = ?
                """,
                overall_score,
                fit_score,
                need_score,
                timing_score,
                contactability_score,
                service_fit_score,
                confidence_score,
                explanation_json,
                model_version,
                now,
                business_id,
            )
        else:
            score_id = "score_" + uuid.uuid4().hex
            await self._db.run(
                """
                INSERT INTO lead_scores (
                    id, business_id, overall_score, fit_score, need_score,
                    timing_score, contactability_score, service_fit_score,
                    confidence_score, explanation_json, model_version, scored_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                score_id,
                business_id,
                overall_score,
                fit_score,
                need_score,
                timing_score,
                contactability_score,
                service_fit_score,
                confidence_score,
                explanation_json,
                model_version,
                now,
            )
        result = await self.get_by_business_id(business_id)
        assert result is not None
        return result
