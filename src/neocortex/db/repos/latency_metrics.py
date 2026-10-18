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

from neocortex.db.d1 import D1


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values) * 10) / 10


class LatencyMetricsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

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
        await self._db.run(
            """
            INSERT INTO latency_metrics (
                id, type, reply_gap_ms, speech_ms,
                completion_tokens, prompt_tokens, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            metric_id,
            type,
            reply_gap_ms,
            speech_ms,
            completion_tokens,
            prompt_tokens,
            now,
        )
        row = await self._db.first(
            "SELECT * FROM latency_metrics WHERE id = ?", metric_id
        )
        assert row is not None
        return row

    async def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self._db.all(
            """
            SELECT * FROM latency_metrics
            ORDER BY recorded_at DESC LIMIT ?
            """,
            limit,
        )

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
