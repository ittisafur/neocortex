"""Repo for the `latency_metrics` table. See `infra/migrations/0005_voice.sql`.

Ported from `sales-agent/src/db/index.ts` (`insertMetric`/`getLatency`).
Optional numeric fields that were nullable in sales-agent are `0` here
(never-NULL convention); `get_latency` treats `0` as "absent" when
averaging, matching the source's null-filter semantics as closely as the
schema allows.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from neocortex.db.models import LatencyMetric
from neocortex.db.session import Database, row_to_dict


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values) * 10) / 10


class LatencyMetricsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def create(
        self,
        *,
        type: str,
        reply_gap_ms: float = 0,
        speech_ms: float = 0,
        completion_tokens: int = 0,
        prompt_tokens: int = 0,
    ) -> dict[str, Any]:
        """Insert one metric row (`POST /internal/metrics`)."""
        metric_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._db.session() as session:
            session.add(
                LatencyMetric(
                    id=metric_id,
                    type=type,
                    reply_gap_ms=reply_gap_ms,
                    speech_ms=speech_ms,
                    completion_tokens=completion_tokens,
                    prompt_tokens=prompt_tokens,
                    recorded_at=now,
                )
            )
        with self._db.session() as session:
            row = session.scalars(
                select(LatencyMetric).where(LatencyMetric.id == metric_id)
            ).first()
            assert row is not None
            return row_to_dict(row)

    async def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(LatencyMetric)
                .order_by(LatencyMetric.recorded_at.desc())
                .limit(limit)
            ).all()
            return [row_to_dict(row) for row in rows]

    async def get_latency(self) -> dict[str, Any]:
        """Summary shape returned by sales-agent's `getLatency` (and the
        admin latency tiles that read it).
        """
        turns = await self.list_recent(50)
        gaps = [float(t["reply_gap_ms"]) for t in turns if t.get("reply_gap_ms")]
        speech = [float(t["speech_ms"]) for t in turns if t.get("speech_ms")]
        return {
            "turns": [
                {
                    "type": t["type"],
                    "reply_gap_ms": t["reply_gap_ms"] or None,
                    "speech_ms": t["speech_ms"] or None,
                    "completion_tokens": t["completion_tokens"] or None,
                    "prompt_tokens": t["prompt_tokens"] or None,
                    "recorded_at": t["recorded_at"],
                }
                for t in turns[:20]
            ],
            "count": len(turns),
            "summary": {
                "avg_reply_gap_ms": _avg(gaps),
                "last_reply_gap_ms": gaps[0] if gaps else None,
                "avg_speech_ms": _avg(speech),
                "last_speech_ms": speech[0] if speech else None,
            },
        }
