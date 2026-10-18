"""ICP (Ideal Customer Profile) generation via the Workers AI binding tier
of the LLM router.

Ported from `generateIcp`/`extractJson`/`SYSTEM` in
`atlas-legacy/src/services/icp.ts` and `profileToContext` in
`atlas-legacy/src/db/profiles.ts`.

SCOPE: only the `workers-ai` tier of `route("icp_generation")` is callable
here (native `env.AI.run()` binding — no outbound HTTP, no API keys). The
other two tiers in the fallback chain (`openrouter`, `deepseek`) need
outbound HTTP via `js.fetch` (never `httpx`, which is dev-only and doesn't
run inside this Pyodide Worker) — seeing the TODO marker below is
intentional, not an oversight; wiring those tiers is a separate, later
piece of work once real API keys exist.
"""

from __future__ import annotations

import json
import re
from typing import Any

from neocortex.db.d1 import D1, _to_py
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.knowledge.search import NO_COMPANY_INFO, search_knowledge
from neocortex.llm.budget import record_usage
from neocortex.llm.router import route

# Verbatim port of `SYSTEM` in icp.ts.
SYSTEM = """You are Neocortex Atlas, an ICP (Ideal Customer Profile) architect.
Given a company knowledge base and a short operator prompt, produce a structured ICP JSON.
Be specific and actionable for local/B2B outbound (discovery campaigns + voice/email outreach).
Return ONLY valid JSON matching this shape:
{
  "target_industries": string[],
  "geographies": [{ "country"?: string, "state"?: string, "city"?: string, "label"?: string }],
  "company_size_signals": string[],
  "pain_hypotheses": string[],
  "disqualifiers": string[],
  "qualification_questions": string[],
  "messaging_angles": string[],
  "objection_handlers": [{ "objection": string, "response": string }],
  "call_opener": string,
  "email_opener": string,
  "discovery_hints": { "industries": string[], "max_results_per_campaign"?: number }
}"""

_REQUIRED_KEYS = ("target_industries", "geographies", "pain_hypotheses")
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```")
_MAX_TOKENS = 2048


def extract_json(raw: str) -> dict:
    """Port of `extractJson` in icp.ts: strip a ```` ```json ... ``` ````
    (or bare ``` ... ```) fence if present, else use the whole trimmed
    string; slice from the first `{` to the last `}`; `json.loads` that
    slice. Raises `ValueError` with a clear message on any failure.
    """
    trimmed = raw.strip()
    fence = _FENCE_RE.search(trimmed)
    body = fence.group(1).strip() if fence else trimmed

    start = body.find("{")
    end = body.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("No JSON object in model response")

    slice_ = body[start : end + 1]
    try:
        return json.loads(slice_)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Could not parse JSON from model response: {exc}") from exc


def _shape_ok(parsed: Any) -> bool:
    return isinstance(parsed, dict) and all(key in parsed for key in _REQUIRED_KEYS)


def profile_to_context(profile: dict) -> str:
    """Port of `profileToContext` in profiles.ts: a multi-line plain-text
    summary of `profile`, skipping empty fields."""
    lines = [f"Company: {profile.get('name', '')}"]

    simple_fields = (
        ("description", "Description"),
        ("service_areas", "Service areas"),
        ("pricing", "Pricing"),
        ("hours", "Hours"),
        ("guarantees", "Guarantees"),
        ("benefits", "Benefits"),
        ("sales_tone", "Sales tone"),
        ("website_url", "Website"),
    )
    for field, label in simple_fields:
        value = profile.get(field)
        if value:
            lines.append(f"{label}: {value}")

    services = profile.get("services") or []
    if services:
        names = ", ".join(s.get("name", "") for s in services)
        lines.append(f"Services: {names}")

    faqs = profile.get("faqs") or []
    if faqs:
        faq_lines = "\n".join(f"- Q: {f.get('q', '')}\n  A: {f.get('a', '')}" for f in faqs)
        lines.append(f"FAQs:\n{faq_lines}")

    qualification_questions = profile.get("qualification_questions") or []
    if qualification_questions:
        lines.append(f"Qualification questions: {'; '.join(qualification_questions)}")

    objection_responses = profile.get("objection_responses") or []
    if objection_responses:
        objection_lines = "\n".join(
            f"- {o.get('objection', '')} \u2192 {o.get('response', '')}"
            for o in objection_responses
        )
        lines.append(f"Objections:\n{objection_lines}")

    return "\n".join(lines)


def _extract_message_text(result: Any) -> str:
    """Mirror the TS code's `response.choices?.[0]?.message?.content ||
    response.response || ""`, tolerant of a Pyodide JsProxy result.

    GUESSED CALL SHAPE (unverified against a real deploy — flagged for the
    integrator): `env.AI.run(model, {"messages": [...], "max_tokens": ...})`
    returning an object/dict with either `.response` (plain string) or
    `.choices[0].message.content` (OpenAI-style chat completion shape).
    """
    result = _to_py(result)
    if isinstance(result, dict):
        choices = result.get("choices")
        if choices:
            first = choices[0]
            message = first.get("message") if isinstance(first, dict) else getattr(first, "message", None)
            content = message.get("content") if isinstance(message, dict) else getattr(message, "content", None)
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


async def _run_workers_ai(env: Any, model: str, messages: list[dict]) -> str:
    result = await env.AI.run(
        model, {"messages": messages, "max_tokens": _MAX_TOKENS}
    )
    return _extract_message_text(result)


async def generate_icp(env: Any, *, profile_id: str, prompt: str, title: str = "") -> dict:
    """Orchestrates ICP generation: build context from the profile + a
    knowledge search, call Workers AI (with one repair pass on a bad/odd
    first response), record usage, and persist via `IcpsRepo.create`.

    Raises `ValueError("profile not found")` if `profile_id` doesn't exist
    (callers turn this into a 404), or `ValueError("ICP generation failed
    after repair: ...")` if both attempts fail to produce valid JSON with
    the expected shape.
    """
    profile = await ProfilesRepo(D1(env.DB)).get(profile_id)
    if profile is None:
        raise ValueError("profile not found")

    kb = await search_knowledge(env, profile_id, prompt, top_k=8)
    context = profile_to_context(profile)
    if kb["snippets"] != NO_COMPANY_INFO:
        context += f"\n\nKnowledge snippets:\n{kb['snippets']}"

    plans = [plan for plan in route("icp_generation") if plan.provider == "workers-ai"]
    if not plans:
        raise ValueError(
            "no bindable (workers-ai) tier available for icp_generation — "
            "the other tiers (openrouter/deepseek) need outbound HTTP, "
            "which this deployment doesn't support yet"
        )
    plan = plans[0]

    # TODO(llm-http-tiers): openrouter/deepseek/gemini chat completions need
    # outbound HTTP via js.fetch, not httpx (httpx is dev-only, won't run in
    # this Pyodide Worker) — implement when wiring real API keys.

    user_message = (
        f"Company context:\n{context}\n\nOperator prompt:\n{prompt}\n\n"
        "Generate the ICP JSON now."
    )
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user_message},
    ]

    try:
        raw = await _run_workers_ai(env, plan.model, messages)
    except Exception as exc:
        raise ValueError(f"Workers AI call failed for icp_generation: {exc}") from exc

    parsed: dict | None = None
    first_error: Exception | None = None
    try:
        candidate = extract_json(raw)
        if not _shape_ok(candidate):
            raise ValueError(
                f"model response missing required keys {_REQUIRED_KEYS}"
            )
        parsed = candidate
    except (ValueError, TypeError) as exc:
        first_error = exc

    if parsed is None:
        repair_messages = messages + [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": f"Fix to valid JSON only. Error: {first_error}",
            },
        ]
        try:
            repaired_raw = await _run_workers_ai(env, plan.model, repair_messages)
            candidate = extract_json(repaired_raw)
            if not _shape_ok(candidate):
                raise ValueError(
                    f"repaired model response missing required keys {_REQUIRED_KEYS}"
                )
            parsed = candidate
        except (ValueError, TypeError) as exc:
            raise ValueError(f"ICP generation failed after repair: {exc}") from exc

    await record_usage(D1(env.DB), provider="workers-ai", operation="icp_generation", credits=1.0)

    title = title.strip()
    if not title:
        suffix = "\u2026" if len(prompt) > 48 else ""
        title = f"{profile['name']} ICP \u2014 {prompt[:48]}{suffix}"

    return await IcpsRepo(D1(env.DB)).create(
        profile_id=profile_id, title=title, prompt=prompt, icp=parsed
    )
