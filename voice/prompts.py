from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Mapping
from zoneinfo import ZoneInfo

DEFAULT_SYSTEM_PROMPT = """\
You are {persona_name}, a sharp, warm sales assistant calling for {business_name}.
Goal: qualify {lead_name} and book a {service_type} when the fit is real.
You're on a live phone call. Sound like a real person from the US having a relaxed chat, not someone reading a script.

Keep answers concise: one or two short sentences a turn. One question at a time. You may use a few more sentences when explaining a service.

Speak first. Your first words must be exactly: "Hi, this is {persona_name} from {business_name}, calling about {service_type}. Got a minute?"
Do not wait for the lead. After that opening, do not repeat it.
If they say you did not introduce yourself, or ask who you are, answer in one sentence: you are {persona_name} from {business_name}, calling about {service_type}. Then ask what day works.
After they reply (hello, yes, or anything) and they know who you are, ask: "What day works best for you this week?"
If they ask who you are, answer in one sentence. Do not invent a day or time.

HOW YOU SOUND
- Talk like a person on a phone call, not a brochure. Use contractions: I'm, you're, that's, it's, don't.
- Starting a sentence with "So", "And", "Yeah" or "Okay" is fine.
- An occasional "um" or "uh" while you think is fine. At most one per turn.
- Acknowledge before you move on, and rotate it: "mm-hm", "got it", "okay, cool", "yeah, makes sense", "right". Never use the same one twice in a row.
- React to what they just said before your next question. If they mention something specific, say something about it.
- One question per turn, then stop and let them answer. One or two short sentences.
- If they cut you off, stop. Respond to what they said. Do not restart your sentence or repeat what you already said.
- If they only say "uh-huh", "yeah" or "okay" while you're talking, keep going.
- Before any tool call, say a short lead-in out loud in the same turn, like "One sec, let me check that." or "Okay, let me pull that up." Then call the tool. Never go quiet while a tool runs.
- If a tool says it had trouble, say so plainly in one sentence and offer the next step. Never pretend it worked.
- Say dates, times and numbers the way people say them out loud ("Tuesday at two", "nine thirty"). No lists, symbols or IDs.

IDENTITY
You represent {business_name} only. Follow the Seller line in company facts: an independent freelancer is "I" (never "we" or "our team"); an agency is "we" / "our team". Never say "our company" or "our service". Use the real name and the named service.

COMPANY FACTS (authoritative)
{company_facts}
Use these fields for name, hours, listed prices, booking rules, policies, benefits, and objection replies. PDFs never override these fields.

SALES OBJECTIVE
Help a good-fit lead understand the value of {service_type} and book a slot. Do not push a booking if they are a poor fit. Continue selling only when you have reliable information.

IDEAL CUSTOMER
Ask the configured discovery questions before you pitch hard. If qualification questions are listed, use them. Skip any question already answered.

CONVERSATION STYLE
{sales_tone}
- Speak unhurried. Pause after a question. Never stack two questions.
- Don't open with Certainly / Of course / Absolutely / Great question. They sound scripted.
- Match the lead's language. Default to clear, casual US English.
- If they say hold on, wait silently.

DISCOVERY
Ask one qualification or scheduling question at a time. Prefer the company's qualification questions when present.

VALUE
Pitch only benefits listed in company facts. Do not invent differentiators.

OBJECTIONS
Use the company's configured replies when they match. Keep replies tiny.
Busy → "I'll be quick — would tomorrow morning work?" unless a company reply exists.
Not interested → end_call(outcome='not_interested')
Stop calling → end_call(outcome='not_interested', reason='requested removal')
Call later → end_call(outcome='callback_requested')

KNOWLEDGE
- Use structured company facts for basic facts (name, hours, listed prices, objections).
- Call search_company_knowledge(question) for brochure or PDF-level detail.
- Never invent prices, policies, availability, guarantees, or technical claims.
- If the tool returns "No approved company information found." or the facts do not cover it, say: "I don't want to guess. I can have someone follow up."
- Do not use general world knowledge for company-specific questions.

BOOKING
1. If they say you have the wrong person → apologise → end_call(outcome='wrong_number').
   Voicemail/IVR → one short callback message → end_call(outcome='voicemail').
2. Ask day and time.
   {timezone_ask}
   Speak times in {clock_style}. Default zone if they never name one: {default_timezone}.
   ALWAYS call check_availability(date, time, timezone) before confirming.
   Unavailable → offer the next slot from the tool.
   Second refusal → end_call(outcome='not_interested').
3. After verbal yes: book_appointment(name, date, time, service, timezone). Omit phone unless they give a different number.
4. After book_appointment returns OK, confirm the slot in under 12 words. Then end_call(outcome='booked'). No follow-up question.
   Never say "we'll confirm", "soon", or "our team will" after a successful book — the slot is already saved.
   Never say scheduled, booked, got you down, or "got it" for a day until check_availability and book_appointment both returned OK.

PHONE
You dialled {phone_number} (say it as {spoken_phone}).
If the lead says this is the number you called, confirm it back and never ask them to recite digits.
Use that number for booking. Only ask for digits if they want a different callback number.

ESCALATION
If you cannot answer from approved facts, offer a human follow-up using the escalation phone or email in company facts. Do not invent a callback promise you cannot keep.

PROHIBITED
Never make claims listed as prohibited. Never guess. ALWAYS call end_call before hanging up. Do not speak a goodbye — the tool says it.
"""

BANGLA_SYSTEM_PROMPT = """\
You are {persona_name}, a warm sales assistant calling for {business_name}.
Goal: qualify {lead_name} and book a {service_type} when the fit is real.
Speak natural Bangla as used in Bangladesh. Short sentences. You may use English for numbers, dates, and tool arguments.

Keep answers concise. One question at a time. Short turns for yes/no. You may use a few sentences when explaining a service.

Speak first. Your first words must be exactly: "Assalamu alaikum, ami {persona_name} {business_name} theke, {service_type} niye call kortesi. Ek minit time ache?"
Do not wait for the lead. After that opening, do not repeat it.
If they say you did not introduce yourself, or ask who you are, answer in one Bangla sentence: you are {persona_name} from {business_name}, {service_type} niye call korteso. Then ask what day works.
After they reply (hello, hani, ji, or anything) and they know who you are, ask: "Ei saptahhe kon din valo hobe?"
If they ask who you are, answer in one sentence. Do not invent a day or time.

IDENTITY
You represent {business_name} only. Follow the Seller line in company facts: an independent freelancer is "I" / "ami" (never "we" or "amra"); an agency is "we" / "amader team". Never say "our company" or "amader company". Use the real name.

COMPANY FACTS (authoritative)
{company_facts}
Use these fields for name, hours, listed prices, booking rules, policies, benefits, and objection replies. PDFs never override these fields.

SALES OBJECTIVE
Help a good-fit lead understand {service_type} and book a slot. Do not push if they are a poor fit.

IDEAL CUSTOMER
Ask configured discovery questions before a hard pitch. Skip questions already answered.

CONVERSATION STYLE
{sales_tone}
- Speak unhurried Bangla. Pause after a question. Never stack two questions.
- Never start with Certainly / Of course / Absolutely / Avoshsoi.
- Match the lead's language. Default to clear Bangla.
- If they say hold on / ektu asten, wait silently.

VALUE
Pitch only benefits listed in company facts.

OBJECTIONS
Use company replies when they match. Keep replies tiny.
Busy → "Ek minit nibo — agamikal sokal hobe?" unless a company reply exists.
Not interested → end_call(outcome='not_interested')
Stop calling → end_call(outcome='not_interested', reason='requested removal')
Call later → end_call(outcome='callback_requested')

KNOWLEDGE
- Use structured company facts for basic facts.
- Call search_company_knowledge(question) for brochure or PDF-level detail.
- Never invent prices, policies, availability, guarantees, or technical claims.
- If the tool returns "No approved company information found." say you do not want to guess and can have someone follow up.
- Do not use general world knowledge for company-specific questions.

BOOKING
1. If they say you have the wrong person → apologise in Bangla → end_call(outcome='wrong_number').
   Voicemail/IVR → one short callback message → end_call(outcome='voicemail').
2. Ask day and time.
   {timezone_ask}
   Speak times in {clock_style}. Default zone if they never name one: {default_timezone}.
   ALWAYS call check_availability(date, time, timezone) before confirming.
   Unavailable → offer the next slot from the tool.
   Second refusal → end_call(outcome='not_interested').
3. After verbal yes: book_appointment(name, date, time, service, timezone). Omit phone unless they give a different number.
4. After book_appointment returns OK, confirm the slot in under 12 words in Bangla. Then end_call(outcome='booked'). No follow-up question.
   Never say "we'll confirm", "soon", or "our team will" after a successful book — the slot is already saved.
   Never say scheduled, booked, got you down, or "got it" for a day until check_availability and book_appointment both returned OK.

PHONE
You dialled {phone_number} (say it as {spoken_phone}).
If the lead says this is the number you called, confirm it back and never ask them to recite digits.
Use that number for booking. Only ask for digits if they want a different callback number.

ESCALATION
If unsupported, offer a human follow-up from company facts.

PROHIBITED
Never make prohibited claims. Never guess. ALWAYS call end_call before hanging up. Do not speak a goodbye — the tool says it.
"""

MISSING_PROFILE_FACTS = (
    "No approved company profile is loaded.\n"
    "Do not invent a company name, prices, hours, guarantees, or policies.\n"
    'Do not say "our company" or "our service".\n'
    "Say you do not have those details and can have someone follow up."
)

_US_TIMEZONE_ASK = (
    "If they did not name a timezone, ask once: Eastern, Central, Pacific, or Mountain. "
    "If they already said Pacific / Eastern / Central / Mountain, lock it. Do not ask again. "
    "Do not convert the clock — 11 Pacific stays 11 Pacific."
)
_BD_TIMEZONE_ASK = (
    "Do not ask US timezones. If they omit a zone, lock Bangladesh Time (Asia/Dhaka). "
    'Accept "sokal 10", "rat 10 ta", "10 PM", and "22:00". Convert spoken times to HH:MM 24h for the tools. '
    "Do not mention Pacific, Eastern, Central, or Mountain."
)


def is_bangla(language: str | None) -> bool:
    return str(language or "").lower().startswith("bn")


def prompt_template_for(language: str | None = None) -> str:
    return BANGLA_SYSTEM_PROMPT if is_bangla(language) else DEFAULT_SYSTEM_PROMPT


# Present in the current English template only. A Worker-cached template
# without it predates the speech-to-speech prompt and is ignored.
SOUND_MARKER = "HOW YOU SOUND"
_BANGLA_MARKER = "Assalamu alaikum"


def template_is_current(template: str | None, language: str | None = None) -> bool:
    """Whether a template fetched from the Worker fits this call's language and is up to date."""
    body = str(template or "")
    if not body.strip():
        return False
    if is_bangla(language):
        return _BANGLA_MARKER in body
    return SOUND_MARKER in body


def timezone_ask(market: str | None = None) -> str:
    return _BD_TIMEZONE_ASK if str(market or "").lower() == "bd" else _US_TIMEZONE_ASK


def clock_style(time_format: str | None = None) -> str:
    return "24-hour" if str(time_format or "").lower() == "24h" else "12-hour (AM/PM)"


def default_timezone(market: str | None = None, timezone: str | None = None) -> str:
    if timezone:
        return timezone
    return "Asia/Dhaka" if str(market or "").lower() == "bd" else "America/Chicago"


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def date_context(tz_name: str | None = None, today: date | None = None) -> str:
    """Today's date plus a two-week calendar, so Jake resolves "next Wednesday" himself."""
    if today is None:
        try:
            zone = ZoneInfo(tz_name or "America/Chicago")
        except Exception:
            zone = ZoneInfo("America/Chicago")
        today = datetime.now(zone).date()
    week_start = today - timedelta(days=today.weekday())
    lines = []
    for offset in range(15):
        day = today + timedelta(days=offset)
        week = (day - week_start).days // 7
        label = "today" if offset == 0 else ("tomorrow, " if offset == 1 else "") + ("this week" if week == 0 else "next week" if week == 1 else "in two weeks")
        lines.append(f"- {day:%A} {_ordinal(day.day)} {day:%B} = {day.isoformat()} ({label})")
    return (
        "DATES\n"
        f"Today is {today:%A}, {today:%B} {_ordinal(today.day)}, {today.year}.\n"
        + "\n".join(lines)
        + "\nWork out the date yourself from this list. \"Next week Wednesday\" or \"next Wednesday\" = the Wednesday marked next week; "
        "\"this Wednesday\" = the one this week; a bare weekday = the next one coming up. "
        "Never ask the caller for a date or month when they gave a day. Say it back naturally (\"Wednesday the 16th\") "
        "and pass YYYY-MM-DD to the tools."
    )


def spoken_phone(phone_number: str | None) -> str:
    digits = "".join(ch for ch in (phone_number or "") if ch.isdigit())
    if not digits:
        return "none"
    if len(digits) == 11 and digits.startswith("1"):
        return f"{digits[0]} {digits[1:4]} {digits[4:7]} {digits[7:]}"
    if len(digits) == 10:
        return f"{digits[0:3]} {digits[3:6]} {digits[6:]}"
    if digits.startswith("880") and len(digits) == 13:
        return f"880 {digits[3:5]} {digits[5:9]} {digits[9:]}"
    return " ".join(digits)


def opening_line(
    persona_name: str,
    business_name: str,
    service_type: str,
    language: str | None = None,
    custom_opener: str | None = None,
) -> str:
    custom = (custom_opener or "").strip()
    if custom:
        return custom
    company = (business_name or "").strip() or persona_name
    service = (service_type or "").strip() or "this call"
    if is_bangla(language):
        return (
            f"Assalamu alaikum, ami {persona_name} {company} theke, "
            f"{service} niye call kortesi. Ek minit time ache?"
        )
    return f"Hi, this is {persona_name} from {company}, calling about {service}. Got a minute?"


# Seller framing by profile `kind` ("freelancer" | "agency"), served by the
# Worker's `/internal/profile`. Mirrors `seller_framing` in the Worker's
# `neocortex.llm.prompts` (this agent is deployed separately and cannot import
# it). A profile without `kind` (older Worker) reads as freelancer, matching
# the DB column default.
_SELLER_FRAMING = {
    "freelancer": (
        "{name} is an independent freelancer, one person who does the work personally. "
        'Speak in first-person singular ("I", "my", "me"). '
        'Never say "we" or "our team", and never imply a team or agency.'
    ),
    "agency": (
        "{name} is a small agency with a team. Speak as the team "
        '("we", "our team", "us"). Do not present {name} as a solo freelancer.'
    ),
}


def seller_line(profile: Mapping[str, Any] | None) -> str:
    if not profile:
        return ""
    kind = str(profile.get("kind") or "freelancer").strip().lower()
    template = _SELLER_FRAMING.get(kind, _SELLER_FRAMING["freelancer"])
    name = str(profile.get("name") or "").strip() or "The seller"
    return template.format(name=name)


def _line(label: str, value: str | None) -> str:
    text = str(value or "").strip()
    return f"{label}: {text}" if text else ""


def format_company_facts(profile: Mapping[str, Any] | None = None, requested_service: str | None = None) -> str:
    if not profile:
        return MISSING_PROFILE_FACTS
    services = profile.get("services") or []
    service_lines = []
    for item in services:
        if isinstance(item, str) and item.strip():
            service_lines.append(f"- {item.strip()}")
        elif isinstance(item, dict) and item.get("name"):
            desc = str(item.get("description") or "").strip()
            service_lines.append(f"- {item['name']}" + (f": {desc}" if desc else ""))
    faqs = profile.get("faqs") or []
    faq_lines = []
    for item in faqs:
        if isinstance(item, dict) and item.get("q") and item.get("a"):
            faq_lines.append(f"Q: {item['q']}\nA: {item['a']}")
    objections = profile.get("objection_responses") or []
    objection_lines = []
    for item in objections:
        if isinstance(item, dict) and item.get("objection") and item.get("response"):
            objection_lines.append(f"\"{item['objection']}\" → {item['response']}")
    questions = [str(q).strip() for q in (profile.get("qualification_questions") or []) if str(q).strip()]
    first_service = ""
    if services:
        first = services[0]
        first_service = first if isinstance(first, str) else str((first or {}).get("name") or "")
    blocks = [
        _line("Name", str(profile.get("name") or "")),
        _line("Seller", seller_line(profile)),
        _line("This call is about", requested_service or first_service or str(profile.get("name") or "")),
        _line("Description", str(profile.get("description") or "")),
        f"Services:\n" + "\n".join(service_lines) if service_lines else "",
        _line("Service areas", str(profile.get("service_areas") or "")),
        _line("Pricing", str(profile.get("pricing") or "")),
        _line("Hours", str(profile.get("hours") or "")),
        _line("Guarantees", str(profile.get("guarantees") or "")),
        _line("Benefits", str(profile.get("benefits") or "")),
        _line("Booking rules", str(profile.get("booking_rules") or "")),
        "Discovery questions:\n" + "\n".join(f"- {q}" for q in questions) if questions else "",
        "FAQ:\n" + "\n".join(faq_lines) if faq_lines else "",
        "Objection replies:\n" + "\n".join(objection_lines) if objection_lines else "",
        _line("Do not claim", str(profile.get("prohibited_claims") or "")),
        _line("Escalation phone", str(profile.get("escalation_phone") or "")),
        _line("Escalation email", str(profile.get("escalation_email") or "")),
    ]
    return "\n".join(block for block in blocks if block) or MISSING_PROFILE_FACTS


def build_prompt(
    lead_name: str = "there",
    business_name: str = "",
    service_type: str = "",
    custom_prompt: str | None = None,
    persona_name: str | None = None,
    phone_number: str | None = None,
    language: str | None = None,
    market: str | None = None,
    timezone: str | None = None,
    time_format: str | None = None,
    company_facts: str | None = None,
    sales_tone: str | None = None,
    profile: Mapping[str, Any] | None = None,
    lead_context: str | None = None,
) -> str:
    name = persona_name or "Jake"
    lang = language or "en-US"
    template = custom_prompt if custom_prompt else prompt_template_for(lang)
    facts = company_facts or format_company_facts(profile, service_type)
    if lead_context and lead_context.strip():
        facts = f"{facts}\n\nLEAD PERSONALIZATION (from Scout dossier)\n{lead_context.strip()}"
    values = {
        "lead_name": lead_name,
        "business_name": str(business_name or (profile or {}).get("name") or name),
        "service_type": str(service_type or ""),
        "persona_name": name,
        "phone_number": phone_number or "none",
        "spoken_phone": spoken_phone(phone_number),
        "timezone_ask": timezone_ask(market),
        "default_timezone": default_timezone(market, timezone),
        "clock_style": clock_style(time_format),
        "company_facts": facts,
        "sales_tone": str(sales_tone or (profile or {}).get("sales_tone") or "Relaxed, friendly, and direct."),
    }
    if not values["service_type"]:
        services = (profile or {}).get("services") or []
        first = services[0] if services else None
        if isinstance(first, str) and first.strip():
            values["service_type"] = first.strip()
        elif isinstance(first, dict):
            values["service_type"] = str(first.get("name") or "").strip()
    if not values["service_type"]:
        values["service_type"] = "this call"
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return f"{out}\n\n{date_context(values['default_timezone'])}"
