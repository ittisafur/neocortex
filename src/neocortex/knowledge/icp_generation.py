"""ICP (Ideal Customer Profile) generation via the LLM router.

Ported from `generateIcp`/`extractJson`/`SYSTEM` in
`atlas-legacy/src/services/icp.ts` and `profileToContext` in
`atlas-legacy/src/db/profiles.ts`.

Live calls go through `neocortex.llm.complete.chat_complete` (OpenRouter
first when `OPENROUTER_API_KEY` is set, then Workers AI).
"""

from __future__ import annotations

import json
import re
from typing import Any

from neocortex.db.d1 import D1
from neocortex.db.repos.icps import IcpsRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.knowledge.search import NO_COMPANY_INFO, search_knowledge
from neocortex.llm.complete import chat_complete
from neocortex.llm.prompts import seller_framing

# Port of `SYSTEM` in icp.ts (identity line rebranded).
SYSTEM = """You are Neocortex's ICP architect: you design Ideal Customer Profiles (ICPs).
Given a company knowledge base and a short operator prompt, produce a structured ICP JSON.
Be specific and actionable for local/B2B outbound (discovery campaigns + voice/email outreach).
Write call_opener, email_opener, messaging_angles and objection_handlers in the seller's own voice, following the "Seller:" line in the company context (independent freelancer: "I"; agency: "we" / "our team").
company_size_signals use facts we have: Google review count and number of locations. For small local businesses say "under 500 Google reviews" unless the operator gives a number, and never below 100.
disqualifiers are only those the operator named, plus ones checkable from a website or Google listing (franchise, existing online booking, wrong trade, outside the area). Never judge design or age.
Openers have no brackets or placeholders, and make no claim about the reader.
target_industries, geographies and discovery_hints describe the CUSTOMERS to find, as named in the operator's title and prompt. Those always win over the seller's own location, service areas and industries, which only apply when the operator names none.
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
_PLACEHOLDER_RE = re.compile(r"\[[^\[\]]+\]")
_GREETING_PLACEHOLDER_RE = re.compile(
    r"^(?:(?:hi|hello|hey|dear)\s+)?\[[^\[\]]+\]", re.IGNORECASE
)
_MAX_TOKENS = 2048
_NOTICED_RE = re.compile(r"\bi(?:'ve|\s+have)?\s+(?:just\s+)?(?:noticed|saw)\b", re.IGNORECASE)
_OPENER_FALLBACK = "Hi, I work with local service businesses."
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _strip_opener_placeholders(text: str) -> str:
    """Drop `[...]` tokens from an opener: a leading greeting becomes 'Hi there'."""
    raw = str(text or "")
    if not _PLACEHOLDER_RE.search(raw):
        return raw
    replaced = _GREETING_PLACEHOLDER_RE.sub("Hi there", raw, count=1)
    cleaned = _PLACEHOLDER_RE.sub("", replaced)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return cleaned.strip()


def _drop_noticed_sentences(text: str) -> str:
    """Openers are written before any site is read, so 'I noticed' is a guess."""
    raw = str(text or "").strip()
    kept = [
        part
        for part in _SENTENCE_RE.split(raw)
        if part and not _NOTICED_RE.search(part.strip())
    ]
    return " ".join(kept).strip() or _OPENER_FALLBACK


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
    seller = seller_framing(profile.get("kind") or "freelancer", profile.get("name", ""))
    if seller:
        lines.append(seller)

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


async def generate_icp(env: Any, *, profile_id: str, prompt: str, title: str = "") -> dict:
    """Orchestrates ICP generation: build context from the profile + a
    knowledge search, call the LLM router (with one repair pass on a
    bad/odd first response), and persist via `IcpsRepo.create`.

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

    user_message = (
        f"Company context:\n{context}\n\n"
        + (f"Operator title:\n{title.strip()}\n\n" if title.strip() else "")
        + f"Operator prompt:\n{prompt}\n\n"
        + "Generate the ICP JSON now."
    )
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user_message},
    ]

    try:
        raw, _plan = await chat_complete(
            env,
            task="icp_generation",
            messages=messages,
            max_tokens=_MAX_TOKENS,
            operation="icp_generation",
        )
    except Exception as exc:
        raise ValueError(f"LLM call failed for icp_generation: {exc}") from exc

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
            repaired_raw, _ = await chat_complete(
                env,
                task="icp_generation",
                messages=repair_messages,
                max_tokens=_MAX_TOKENS,
                operation="icp_generation_repair",
            )
            candidate = extract_json(repaired_raw)
            if not _shape_ok(candidate):
                raise ValueError(
                    f"repaired model response missing required keys {_REQUIRED_KEYS}"
                )
            parsed = candidate
        except (ValueError, TypeError) as exc:
            raise ValueError(f"ICP generation failed after repair: {exc}") from exc

    parsed["call_opener"] = _drop_noticed_sentences(
        _strip_opener_placeholders(parsed.get("call_opener") or "")
    )
    parsed["email_opener"] = _drop_noticed_sentences(
        _strip_opener_placeholders(parsed.get("email_opener") or "")
    )

    title = title.strip()
    if not title:
        suffix = "\u2026" if len(prompt) > 48 else ""
        title = f"{profile['name']} ICP \u2014 {prompt[:48]}{suffix}"

    return await IcpsRepo(D1(env.DB)).create(
        profile_id=profile_id, title=title, prompt=prompt, icp=parsed
    )
