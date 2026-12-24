#!/usr/bin/env python3
"""Blind bakeoff of lead-brief prompts across OpenRouter models.

Stdlib only. Reads OPENROUTER_API_KEY from the environment. Writes results
with model names replaced by letters, plus a separate key file and a
readable side-by-side text file.

Each input file is raw brief inputs (`business`, `research`, `contacts`,
`enrichment`, `profile`, `icp`). The script runs `build_facts`, then the
same parser and local clean-up as production.

  python scripts/brief_bakeoff.py leads.json --models MODEL [MODEL ...] --out DIR
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from neocortex.scout.lead_brief import (  # noqa: E402
    BRIEF_JSON_SCHEMA,
    BRIEF_MAX_TOKENS,
    build_facts,
    clean_model_brief,
    parse_model_json,
    passes_basic_rules,
    suggest_services,
)
from neocortex.scout.lead_brief_prompts import bakeoff_messages  # noqa: E402

_DEFAULT_URL = "https://openrouter.ai/api/v1/chat/completions"
_DEFAULT_MODELS = (
    "anthropic/claude-haiku-5.5",
    "deepseek/deepseek-v4.1-flash",
)
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_BLOCKED_DEFAULT_MARKERS = ("sonnet", "opus")


def default_models() -> list[str]:
    """Production-like cheap models. Never defaults to Sonnet or Opus."""
    return [
        model
        for model in _DEFAULT_MODELS
        if not any(marker in model.lower() for marker in _BLOCKED_DEFAULT_MARKERS)
    ]


def _load_input_file(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain a JSON object")
    if "business" not in raw:
        raise ValueError(f"{path} must contain raw brief inputs, including business")
    return raw


def _facts_paths(values: list[str]) -> list[Path]:
    paths: list[Path] = []
    for value in values:
        path = Path(value)
        if path.is_dir():
            paths.extend(sorted(p for p in path.glob("*.json") if p.is_file()))
        elif path.is_file():
            paths.append(path)
        else:
            raise FileNotFoundError(value)
    if not paths:
        raise ValueError("no input files found")
    return paths


def _extract_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if choices:
        message = (choices[0] or {}).get("message") or {}
        content = message.get("content")
        if content:
            return str(content)
    return str(payload.get("response") or "")


def _finish_reason(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if choices and isinstance(choices[0], dict):
        return str(choices[0].get("finish_reason") or "")
    return str(payload.get("finish_reason") or "")


def _thinking_tokens(payload: dict[str, Any]) -> int | None:
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    details = usage.get("completion_tokens_details")
    detail_map = details if isinstance(details, dict) else {}
    for value in (
        usage.get("reasoning_tokens"),
        usage.get("thinking_tokens"),
        detail_map.get("reasoning_tokens"),
        detail_map.get("thinking_tokens"),
    ):
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _cost(payload: dict[str, Any]) -> float | None:
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    cost = usage.get("cost")
    if cost is None:
        cost = payload.get("cost")
    try:
        return float(cost) if cost is not None else None
    except (TypeError, ValueError):
        return None


def production_request_body(
    *,
    model: str,
    messages: list[dict[str, str]],
    json_object: bool = False,
) -> dict[str, Any]:
    """Same request options and schema as production lead_brief calls."""
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": BRIEF_MAX_TOKENS,
        "reasoning": {"enabled": False},
    }
    if json_object:
        body["response_format"] = {"type": "json_object"}
    else:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "lead_brief",
                "strict": True,
                "schema": BRIEF_JSON_SCHEMA,
            },
        }
    return body


def call_openrouter(
    *,
    url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    timeout: float = 120.0,
    json_object: bool = False,
) -> tuple[dict[str, Any], float]:
    body = json.dumps(
        production_request_body(model=model, messages=messages, json_object=json_object)
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://neocortex.ittisafur.com",
            "X-Title": "Neocortex brief bakeoff",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            status = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        if exc.code == 400 and not json_object:
            return call_openrouter(
                url=url,
                api_key=api_key,
                model=model,
                messages=messages,
                timeout=timeout,
                json_object=True,
            )
        raise RuntimeError(f"OpenRouter HTTP {exc.code}: {detail}") from exc
    seconds = time.perf_counter() - started
    if not (200 <= int(status) < 300):
        raise RuntimeError(f"OpenRouter HTTP {status}: {raw[:300]}")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"OpenRouter non-JSON body: {raw[:200]}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("OpenRouter payload was not an object")
    return payload, seconds


def assign_letters(models: list[str], seed: int | None = None) -> dict[str, str]:
    unique = list(dict.fromkeys(models))
    if len(unique) > len(_LETTERS):
        raise ValueError("too many models to hide behind letters")
    order = list(unique)
    rng = random.Random(seed)
    rng.shuffle(order)
    return {model: _LETTERS[i] for i, model in enumerate(order)}


def _prepare(doc: dict[str, Any]) -> dict[str, Any]:
    business = doc.get("business") if isinstance(doc.get("business"), dict) else {}
    research = doc.get("research") if isinstance(doc.get("research"), dict) else None
    contacts = doc.get("contacts") if isinstance(doc.get("contacts"), list) else []
    enrichment = doc.get("enrichment") if isinstance(doc.get("enrichment"), dict) else None
    profile = doc.get("profile") if isinstance(doc.get("profile"), dict) else None
    icp = doc.get("icp") if isinstance(doc.get("icp"), dict) else None
    facts = build_facts(business, research, contacts, enrichment)
    suggested = suggest_services(facts, profile)
    ok, reason = passes_basic_rules(business, facts, contacts)
    messages = bakeoff_messages(
        facts,
        suggested,
        profile,
        icp,
        basic_ok=ok,
        basic_reason=reason,
    )
    return {
        "business": business,
        "research": research,
        "contacts": contacts,
        "enrichment": enrichment,
        "profile": profile,
        "icp": icp,
        "facts": facts,
        "messages": messages,
    }


def _side_by_side(results: list[dict[str, Any]]) -> str:
    by_file: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        by_file.setdefault(str(row.get("facts_file") or ""), []).append(row)
    lines: list[str] = []
    for facts_file, rows in by_file.items():
        lines.append(f"=== {facts_file} ===")
        rows = sorted(rows, key=lambda item: str(item.get("letter") or ""))
        for row in rows:
            lines.append(f"--- {row.get('letter')} ---")
            lines.append(f"finish_reason: {row.get('finish_reason') or ''}")
            thinking = row.get("thinking_tokens")
            lines.append(f"thinking_tokens: {'' if thinking is None else thinking}")
            if row.get("error"):
                lines.append(f"error: {row['error']}")
                lines.append("")
                continue
            cleaned = row.get("cleaned") if isinstance(row.get("cleaned"), dict) else {}
            lines.append(f"verdict: {cleaned.get('verdict') or ''}")
            lines.append(f"headline: {cleaned.get('headline') or ''}")
            for angle in cleaned.get("angles") or []:
                if not isinstance(angle, dict):
                    continue
                lines.append(f"angle {angle.get('id')}: {angle.get('title') or ''}")
                lines.append(f"  hook: {angle.get('hook') or ''}")
                lines.append(f"  cost: {angle.get('cost') or ''}")
                why = angle.get("why_now") or ""
                if why:
                    lines.append(f"  why_now: {why}")
            lines.append("")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _run_one(
    *,
    facts_path: Path,
    prepared: dict[str, Any],
    model: str,
    letter: str,
    api_key: str,
    url: str,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "letter": letter,
        "facts_file": facts_path.name,
        "seconds": 0.0,
        "cost": None,
        "thinking_tokens": None,
        "finish_reason": "",
        "output": "",
        "cleaned": {},
        "error": "",
    }
    try:
        payload, seconds = call_openrouter(
            url=url, api_key=api_key, model=model, messages=prepared["messages"]
        )
        row["seconds"] = round(seconds, 3)
        row["cost"] = _cost(payload)
        row["thinking_tokens"] = _thinking_tokens(payload)
        row["finish_reason"] = _finish_reason(payload)
        raw_text = _extract_text(payload)
        row["output"] = raw_text
        if (row["finish_reason"] or "").strip().lower() == "length":
            raise RuntimeError("OpenRouter finish_reason length")
        if not raw_text.strip():
            raise RuntimeError("OpenRouter empty completion")
        parse_model_json(raw_text)
        row["cleaned"] = clean_model_brief(
            raw_text,
            business=prepared["business"],
            research=prepared["research"],
            contacts=prepared["contacts"],
            enrichment=prepared["enrichment"],
            profile=prepared["profile"],
            icp=prepared["icp"],
        )
    except Exception as exc:  # noqa: BLE001 - recorded per model, bakeoff continues
        row["error"] = str(exc)
    return row


def run_bakeoff(
    *,
    facts_files: list[Path],
    models: list[str],
    out_dir: Path,
    api_key: str,
    url: str = _DEFAULT_URL,
    seed: int | None = None,
    parallel: int = 1,
) -> dict[str, Any]:
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY is not set")
    letters = assign_letters(models, seed=seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    workers = max(1, int(parallel or 1))
    jobs: list[tuple[Path, dict[str, Any], str]] = []
    for facts_path in facts_files:
        prepared = _prepare(_load_input_file(facts_path))
        for model in models:
            jobs.append((facts_path, prepared, model))

    def run_job(job: tuple[Path, dict[str, Any], str]) -> dict[str, Any]:
        facts_path, prepared, model = job
        return _run_one(
            facts_path=facts_path,
            prepared=prepared,
            model=model,
            letter=letters[model],
            api_key=api_key,
            url=url,
        )

    if workers == 1:
        results = [run_job(job) for job in jobs]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run_job, jobs))

    results_path = out_dir / "results.json"
    key_path = out_dir / "key.json"
    compare_path = out_dir / "compare.txt"
    public_rows = []
    for row in results:
        public_rows.append(
            {
                "letter": row["letter"],
                "facts_file": row["facts_file"],
                "seconds": row["seconds"],
                "cost": row["cost"],
                "thinking_tokens": row["thinking_tokens"],
                "finish_reason": row["finish_reason"],
                "output": row["output"],
                "cleaned": row["cleaned"],
                "error": row["error"],
            }
        )
    public = {
        "results": public_rows,
        "letters": sorted(set(letters.values())),
    }
    results_path.write_text(json.dumps(public, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    key = {letter: model for model, letter in letters.items()}
    key_path.write_text(json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    compare_path.write_text(_side_by_side(results), encoding="utf-8")
    return {
        "results_path": str(results_path),
        "key_path": str(key_path),
        "compare_path": str(compare_path),
        "results": public,
        "key": key,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Blind OpenRouter bakeoff for lead briefs")
    parser.add_argument("facts", nargs="+", help="Raw brief input JSON files or directories")
    parser.add_argument("--models", nargs="+", default=default_models())
    parser.add_argument("--out", default="bakeoff-out")
    parser.add_argument("--url", default=os.environ.get("OPENROUTER_BASE_URL") or _DEFAULT_URL)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--parallel", type=int, default=1)
    args = parser.parse_args(argv)
    api_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    try:
        paths = _facts_paths(args.facts)
        run_bakeoff(
            facts_files=paths,
            models=list(args.models),
            out_dir=Path(args.out),
            api_key=api_key,
            url=args.url,
            seed=args.seed,
            parallel=args.parallel,
        )
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        return 1
    print(
        f"wrote {Path(args.out) / 'results.json'}, {Path(args.out) / 'key.json'} "
        f"and {Path(args.out) / 'compare.txt'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
