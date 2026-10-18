"""Live chat completion across LLM provider plans.

Walks `route(task)` cheapest-first, skips deterministic `rules`, respects
daily caps via `has_budget`, and falls through on provider failure.

Providers:
  - `openrouter` — OpenAI-compatible HTTPS via `workers.fetch` (lazy import)
  - `workers-ai` — native `env.AI.run` binding

`deepseek` / `gemini` plans remain in the registry for future HTTP wiring;
they are skipped until implemented.

STRICT: `workers.fetch` is imported inside the OpenRouter call path only —
never at module level — so cold-start stays cheap (see package `__init__`).
"""

from __future__ import annotations

import json
from typing import Any

from neocortex.db.d1 import D1, _to_py
from neocortex.llm.budget import has_budget, record_usage
from neocortex.llm.router import route
from neocortex.llm.types import ProviderPlan
from neocortex.obs import log_event

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_DEFAULT_MAX_TOKENS = 2048


def extract_message_text(result: Any) -> str:
    """OpenAI-style `choices[0].message.content` or Workers AI `response`."""
    result = _to_py(result)
    if isinstance(result, dict):
        choices = result.get("choices")
        if choices:
            first = choices[0]
            message = (
                first.get("message")
                if isinstance(first, dict)
                else getattr(first, "message", None)
            )
            content = (
                message.get("content")
                if isinstance(message, dict)
                else getattr(message, "content", None)
            )
            if content:
                return str(content)
        return str(result.get("response") or "")

    choices = getattr(result, "choices", None)
    if choices:
        first = choices[0]
        message = getattr(first, "message", None)
        content = getattr(message, "content", None)
        if content:
            return str(content)
    return str(getattr(result, "response", "") or "")


def _openrouter_key(env: Any) -> str:
    return str(getattr(env, "OPENROUTER_API_KEY", "") or "").strip()


def _openrouter_model(env: Any, plan: ProviderPlan) -> str:
    override = str(getattr(env, "OPENROUTER_MODEL", "") or "").strip()
    return override or plan.model


async def _run_openrouter(
    env: Any, plan: ProviderPlan, messages: list[dict], max_tokens: int
) -> str:
    api_key = _openrouter_key(env)
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY not set")

    # Lazy: keep `workers` off the llm cold-start path.
    from workers import fetch

    model = _openrouter_model(env, plan)
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://neocortex.ittisafur.com",
        "X-Title": "neocortex",
    }
    res = await fetch(
        _OPENROUTER_URL,
        method="POST",
        headers=headers,
        body=json.dumps(body),
    )
    text = await res.text()
    if not (200 <= res.status < 300):
        raise ValueError(f"OpenRouter HTTP {res.status}: {text[:300]}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"OpenRouter non-JSON body: {text[:200]}") from exc
    out = extract_message_text(payload)
    if not out.strip():
        raise ValueError("OpenRouter empty completion")
    return out


async def _run_workers_ai(
    env: Any, plan: ProviderPlan, messages: list[dict], max_tokens: int
) -> str:
    result = await env.AI.run(
        plan.model, {"messages": messages, "max_tokens": max_tokens}
    )
    out = extract_message_text(result)
    if not out.strip():
        raise ValueError("Workers AI empty completion")
    return out


async def _dispatch(
    env: Any, plan: ProviderPlan, messages: list[dict], max_tokens: int
) -> str:
    if plan.provider == "openrouter":
        return await _run_openrouter(env, plan, messages, max_tokens)
    if plan.provider == "workers-ai":
        return await _run_workers_ai(env, plan, messages, max_tokens)
    raise ValueError(f"provider {plan.provider!r} not wired for live chat yet")


async def chat_complete(
    env: Any,
    *,
    task: str,
    messages: list[dict],
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    operation: str | None = None,
    credits: float = 1.0,
) -> tuple[str, ProviderPlan]:
    """Try each bindable plan for `task` until one returns text.

    Returns `(text, plan_used)`. Raises `ValueError` if every plan is
    skipped (no key / over budget / unwired) or all attempts fail.
    """
    op = operation or task
    db = D1(env.DB)
    errors: list[str] = []

    for plan in route(task):
        if plan.provider == "rules":
            continue
        if plan.provider == "openrouter" and not _openrouter_key(env):
            errors.append("openrouter: no OPENROUTER_API_KEY")
            continue
        if plan.provider not in ("openrouter", "workers-ai"):
            errors.append(f"{plan.provider}: not wired")
            continue
        if not await has_budget(db, plan.provider, plan.daily_cap_credits):
            errors.append(f"{plan.provider}: daily cap hit")
            continue

        try:
            text = await _dispatch(env, plan, messages, max_tokens)
        except Exception as exc:
            msg = f"{plan.provider}/{plan.model}: {exc}"
            errors.append(msg)
            log_event(
                "llm_provider_failed",
                task=task,
                operation=op,
                provider=plan.provider,
                model=plan.model,
                error=str(exc),
            )
            continue

        await record_usage(
            db,
            provider=plan.provider,
            operation=op,
            credits=credits,
            meta={"model": plan.model, "task": task},
        )
        log_event(
            "llm_complete",
            task=task,
            operation=op,
            provider=plan.provider,
            model=_openrouter_model(env, plan)
            if plan.provider == "openrouter"
            else plan.model,
            credits=credits,
        )
        return text, plan

    detail = "; ".join(errors) if errors else "empty chain"
    log_event("llm_complete_exhausted", task=task, operation=op, detail=detail)
    raise ValueError(f"chat_complete({task!r}) exhausted providers: {detail}")
