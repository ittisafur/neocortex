from __future__ import annotations

import asyncio
import time
from typing import Any

from api_client import _MEM, worker_configured, worker_request


def event_ts(ev: Any) -> float:
    ts = getattr(ev, "created_at", None)
    if isinstance(ts, (int, float)) and ts > 0:
        return float(ts)
    return time.time()


def _as_ms(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number < 0:
        return None
    return round(number * 1000.0, 1) if number < 20 else round(number, 1)


def _pick(obj: Any, *names: str) -> Any:
    for name in names:
        if hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return None


def _extract_one(obj: Any) -> dict[str, Any] | None:
    row: dict[str, Any] = {"type": type(obj).__name__}
    speech = _as_ms(_pick(obj, "audio_duration", "speech_duration", "duration"))
    tokens = _pick(obj, "completion_tokens", "output_tokens", "tokens")
    prompt_tokens = _pick(obj, "prompt_tokens", "input_tokens")
    if speech is not None:
        row["speech_ms"] = speech
    if isinstance(tokens, (int, float)):
        row["completion_tokens"] = int(tokens)
    if isinstance(prompt_tokens, (int, float)):
        row["prompt_tokens"] = int(prompt_tokens)
    if len(row) <= 1:
        return None
    return row


async def _post(row: dict[str, Any]) -> None:
    if not worker_configured():
        _MEM["metrics"].insert(0, row)
        return
    try:
        await worker_request("POST", "/internal/metrics", row)
    except Exception:
        _MEM["metrics"].insert(0, row)


def _schedule(coro) -> None:
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        asyncio.run(coro)


def record_turn_gap(quiet_at: float, speak_at: float) -> None:
    gap_s = float(speak_at) - float(quiet_at)
    if gap_s < 0 or gap_s > 60:
        return
    _schedule(_post({"type": "turn_gap", "reply_gap_ms": round(gap_s * 1000.0, 1)}))


# Per-stage latency rows. latency_metrics has no dedicated columns for these,
# so each stage is its own `type` with the value in reply_gap_ms (the same
# column turn_gap uses); `stage_ms` carries it too for a future column.
_STAGES: tuple[tuple[str, str, str], ...] = (
    # (metrics class, attribute, row type)
    ("RealtimeModelMetrics", "ttft", "realtime_ttft"),
    ("LLMMetrics", "ttft", "llm_ttft"),
    ("TTSMetrics", "ttfb", "tts_ttfb"),
    ("EOUMetrics", "end_of_utterance_delay", "eou_delay"),
    ("EOUMetrics", "transcription_delay", "transcription_delay"),
)


def stage_rows(obj: Any) -> list[dict[str, Any]]:
    """TTFT / TTFB / end-of-utterance delay rows for one metrics object."""
    name = type(obj).__name__
    rows: list[dict[str, Any]] = []
    for cls, attr, row_type in _STAGES:
        if name != cls:
            continue
        raw = getattr(obj, attr, None)
        if not isinstance(raw, (int, float)) or raw < 0:
            # RealtimeModelMetrics.ttft is -1 when no audio token was sent.
            continue
        if name == "EOUMetrics" and raw == 0:
            continue
        ms = round(float(raw) * 1000.0, 1)
        rows.append({"type": row_type, "reply_gap_ms": ms, "stage_ms": ms})
    return rows


def record_metrics_event(ev: Any) -> None:
    payload = getattr(ev, "metrics", ev)
    items = payload if isinstance(payload, (list, tuple)) else [payload]
    for item in items:
        row = _extract_one(item)
        if row:
            _schedule(_post(row))
        for stage in stage_rows(item):
            _schedule(_post(stage))
