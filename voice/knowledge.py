from __future__ import annotations

NO_COMPANY_INFO = "No approved company information found."
SCORE_THRESHOLD = 0.35
KNOWLEDGE_TOP_K = 5


def filter_hits(
    hits: list[dict[str, object]],
    active_keys: set[str] | None = None,
    threshold: float = SCORE_THRESHOLD,
) -> list[dict[str, object]]:
    keys = active_keys or set()
    kept: list[dict[str, object]] = []
    for hit in hits:
        text = str(hit.get("text") or "").strip()
        if not text:
            continue
        key = str(hit.get("key") or "")
        if keys and key and key not in keys and not any(key.startswith(item) or item.startswith(key) for item in keys):
            continue
        score = hit.get("score")
        if isinstance(score, (int, float)) and float(score) < threshold:
            continue
        kept.append(hit)
    kept.sort(key=lambda row: float(row.get("score") or 0), reverse=True)
    return kept[:KNOWLEDGE_TOP_K]


def format_snippets(hits: list[dict[str, object]]) -> str:
    if not hits:
        return NO_COMPANY_INFO
    lines: list[str] = []
    for hit in hits:
        text = " ".join(str(hit.get("text") or "").split())[:600]
        key = str(hit.get("key") or "")
        source = key.rsplit("/", 1)[-1] if key else ""
        lines.append(f"{source}: {text}" if source else text)
    return "\n\n".join(lines)
