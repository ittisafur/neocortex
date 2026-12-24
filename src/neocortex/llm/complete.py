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

import asyncio
import json
import re
from typing import Any

from neocortex.db.session import Database
from neocortex.llm.budget import has_budget, record_usage
from neocortex.llm.router import OPENROUTER_MODEL_OVERRIDE_TASKS, route
from neocortex.llm.schemas import ChatCompletionPayload
from neocortex.llm.types import ProviderPlan
from neocortex.obs import error_text, log_event
from neocortex.settings import Settings

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_DEFAULT_MAX_TOKENS = 2048


class SchemaRejected(ValueError):
    """Provider answered 400 (or equivalent) to a json_schema request."""


def _to_py(value: Any) -> Any:
    to_py = getattr(value, "to_py", None)
    if callable(to_py):
        return to_py()
    return value


def extract_message_text(result: Any) -> str:
    """OpenAI-style `choices[0].message.content` or Workers AI `response`."""
    result = _to_py(result)
    if isinstance(result, dict):
        parsed = ChatCompletionPayload.model_validate(result)
        choices = parsed.choices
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
        return str(parsed.response or "")

    choices = getattr(result, "choices", None)
    if choices:
        first = choices[0]
        message = getattr(first, "message", None)
        content = getattr(message, "content", None)
        if content:
            return str(content)
    return str(getattr(result, "response", "") or "")


def _finish_reason_of(choice: Any) -> str:
    if isinstance(choice, dict):
        return str(choice.get("finish_reason") or "")
    return str(getattr(choice, "finish_reason", "") or "")


def extract_finish_reason(result: Any) -> str:
    """`choices[0].finish_reason`, or a top-level Workers AI finish reason."""
    result = _to_py(result)
    if isinstance(result, dict):
        choices = result.get("choices") or []
    else:
        choices = getattr(result, "choices", None)
    if choices:
        return _finish_reason_of(choices[0])
    if isinstance(result, dict):
        return str(result.get("finish_reason") or "")
    return str(getattr(result, "finish_reason", "") or "")


def _openrouter_key(settings: Settings) -> str:
    return settings.OPENROUTER_API_KEY.get_secret_value().strip()


def _openrouter_model(settings: Settings, plan: ProviderPlan, task: str = "") -> str:
    if task in OPENROUTER_MODEL_OVERRIDE_TASKS:
        return settings.OPENROUTER_MODEL or plan.model
    return plan.model


def _openrouter_cost(payload: Any) -> float:
    if not isinstance(payload, dict):
        return 0.0
    usage = payload.get("usage")
    if not isinstance(usage, dict) or "cost" not in usage:
        return 0.0
    try:
        return float(usage.get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0


def _reasoning_body(reasoning: Any) -> dict[str, Any] | None:
    if isinstance(reasoning, dict):
        return reasoning
    if isinstance(reasoning, bool):
        return {"enabled": reasoning}
    return None


def _openrouter_response_format(
    json_schema: dict[str, Any] | None,
    *,
    json_object: bool,
    name: str,
) -> dict[str, Any] | None:
    if json_object:
        return {"type": "json_object"}
    if not json_schema:
        return None
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name or "response",
            "strict": True,
            "schema": json_schema,
        },
    }


def _workers_ai_response_format(
    json_schema: dict[str, Any] | None,
    *,
    json_object: bool,
) -> dict[str, Any] | None:
    if json_object:
        return {"type": "json_object"}
    if not json_schema:
        return None
    return {"type": "json_schema", "json_schema": json_schema}


def _reject_bad_completion(provider: str, text: str, finish_reason: str) -> str:
    reason = (finish_reason or "").strip().lower()
    if reason == "length":
        raise ValueError(f"{provider} finish_reason length")
    if not (text or "").strip():
        raise ValueError(f"{provider} empty completion")
    return text


async def _run_openrouter(
    env: Any,
    plan: ProviderPlan,
    messages: list[dict],
    max_tokens: int,
    settings: Settings,
    task: str = "",
    json_schema: dict[str, Any] | None = None,
    reasoning: Any = None,
    json_object: bool = False,
) -> tuple[str, float]:
    api_key = _openrouter_key(settings)
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY not set")

    # Lazy: keep `workers` off the llm cold-start path.
    from workers import fetch

    model = _openrouter_model(settings, plan, task)
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    reasoning_body = _reasoning_body(reasoning)
    if reasoning_body is not None:
        body["reasoning"] = reasoning_body
    response_format = _openrouter_response_format(
        json_schema, json_object=json_object, name=task or "response"
    )
    if response_format is not None:
        body["response_format"] = response_format
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://neocortex.ittisafur.com",
        "X-Title": "Neocortex",
    }
    res = await fetch(
        _OPENROUTER_URL,
        method="POST",
        headers=headers,
        body=json.dumps(body),
    )
    text = await res.text()
    if res.status == 400 and json_schema and not json_object:
        raise SchemaRejected(f"OpenRouter HTTP 400: {text[:300]}")
    if not (200 <= res.status < 300):
        raise ValueError(f"OpenRouter HTTP {res.status}: {text[:300]}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"OpenRouter non-JSON body: {text[:200]}") from exc
    out = extract_message_text(payload)
    finish = extract_finish_reason(payload)
    _reject_bad_completion("OpenRouter", out, finish)
    return out, _openrouter_cost(payload)


_SCHEMA_ERROR_RE = re.compile(r"schema|response_format|json.?mode|\b400\b", re.IGNORECASE)


async def _run_workers_ai(
    env: Any,
    plan: ProviderPlan,
    messages: list[dict],
    max_tokens: int,
    json_schema: dict[str, Any] | None = None,
    json_object: bool = False,
) -> str:
    payload: dict[str, Any] = {"messages": messages, "max_tokens": max_tokens}
    response_format = _workers_ai_response_format(json_schema, json_object=json_object)
    if response_format is not None:
        payload["response_format"] = response_format
    try:
        result = await env.AI.run(plan.model, payload)
    except Exception as exc:
        detail = error_text(exc)
        if json_schema and not json_object and _SCHEMA_ERROR_RE.search(detail):
            raise SchemaRejected(f"Workers AI schema rejected: {detail}") from exc
        raise
    result = _to_py(result)
    out = extract_message_text(result)
    finish = extract_finish_reason(result)
    _reject_bad_completion("Workers AI", out, finish)
    return out


_REPLY_TIMEOUT_SECONDS = 90.0


async def _timed_dispatch(*args: Any, **kwargs: Any) -> tuple[str, float]:
    """A model that hangs counts as failed, so the next one gets its turn."""
    try:
        return await asyncio.wait_for(_dispatch(*args, **kwargs), _REPLY_TIMEOUT_SECONDS)
    except TimeoutError:
        raise ValueError(f"no reply within {_REPLY_TIMEOUT_SECONDS:.0f}s") from None


async def _dispatch(
    env: Any,
    plan: ProviderPlan,
    messages: list[dict],
    max_tokens: int,
    settings: Settings,
    task: str = "",
    json_schema: dict[str, Any] | None = None,
    reasoning: Any = None,
    json_object: bool = False,
) -> tuple[str, float]:
    if plan.provider == "openrouter":
        return await _run_openrouter(
            env,
            plan,
            messages,
            max_tokens,
            settings,
            task,
            json_schema=json_schema,
            reasoning=reasoning,
            json_object=json_object,
        )
    if plan.provider == "workers-ai":
        return (
            await _run_workers_ai(
                env,
                plan,
                messages,
                max_tokens,
                json_schema=json_schema,
                json_object=json_object,
            ),
            0.0,
        )
    raise ValueError(f"provider {plan.provider!r} not wired for live chat yet")


async def _dispatch_with_schema_fallback(
    env: Any,
    plan: ProviderPlan,
    messages: list[dict],
    max_tokens: int,
    settings: Settings,
    task: str,
    *,
    operation: str,
    json_schema: dict[str, Any] | None,
    reasoning: Any,
) -> tuple[str, float]:
    try:
        return await _timed_dispatch(
            env,
            plan,
            messages,
            max_tokens,
            settings,
            task,
            json_schema=json_schema,
            reasoning=reasoning,
        )
    except SchemaRejected as exc:
        log_event(
            "llm_schema_rejected",
            task=task,
            operation=operation,
            provider=plan.provider,
            model=plan.model,
            error=error_text(exc),
        )
        return await _timed_dispatch(
            env,
            plan,
            messages,
            max_tokens,
            settings,
            task,
            json_schema=json_schema,
            reasoning=reasoning,
            json_object=True,
        )


async def chat_complete(
    env: Any,
    *,
    task: str,
    messages: list[dict],
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    operation: str | None = None,
    credits: float = 1.0,
    json_schema: dict[str, Any] | None = None,
    reasoning: Any = None,
) -> tuple[str, ProviderPlan]:
    """Try each bindable plan for `task` until one returns text.

    Returns `(text, plan_used)`. Raises `ValueError` if every plan is
    skipped (no key / over budget / unwired) or all attempts fail.

    `json_schema` and `reasoning` are optional. Existing tasks omit them
    and keep sending today's request body.
    """
    op = operation or task
    db = Database(env.DB)
    settings = Settings.from_env(env)
    errors: list[str] = []

    for plan in route(task):
        if plan.provider == "rules":
            continue
        if plan.provider == "openrouter" and not _openrouter_key(settings):
            errors.append("openrouter: no OPENROUTER_API_KEY")
            continue
        if plan.provider not in ("openrouter", "workers-ai"):
            errors.append(f"{plan.provider}: not wired")
            continue
        if not await has_budget(db, plan.provider, plan.daily_cap_credits):
            errors.append(f"{plan.provider}: daily cap hit")
            continue

        try:
            text, cost_usd = await _dispatch_with_schema_fallback(
                env,
                plan,
                messages,
                max_tokens,
                settings,
                task,
                operation=op,
                json_schema=json_schema,
                reasoning=reasoning,
            )
        except Exception as exc:
            detail = error_text(exc)
            msg = f"{plan.provider}/{plan.model}: {detail}"
            errors.append(msg)
            log_event(
                "llm_provider_failed",
                task=task,
                operation=op,
                provider=plan.provider,
                model=plan.model,
                error=detail,
            )
            continue

        used_model = (
            _openrouter_model(settings, plan, task)
            if plan.provider == "openrouter"
            else plan.model
        )
        await record_usage(
            db,
            provider=plan.provider,
            operation=op,
            credits=credits,
            cost_usd=cost_usd,
            meta={"model": used_model, "task": task},
        )
        log_event(
            "llm_complete",
            task=task,
            operation=op,
            provider=plan.provider,
            model=used_model,
            credits=credits,
            cost_usd=cost_usd,
        )
        return text, plan

    detail = "; ".join(errors) if errors else "empty chain"
    log_event("llm_complete_exhausted", task=task, operation=op, detail=detail)
    raise ValueError(f"chat_complete({task!r}) exhausted providers: {detail}")
