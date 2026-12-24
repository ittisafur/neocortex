"""Outbound AI-call gate.

An AI voice is an "artificial voice" under the US TCPA (FCC ruling 24-17,
Feb 2024) and calls to mobiles have no B2B exemption; Canada (CRTC), the UK
(PECR/TPS) and the EU (ePrivacy/GDPR) add their own rules. Until line-type
lookup and Do-Not-Call screening exist, the safe policy is:

  * never call a suppressed number;
  * a signed-in staff member may call any other number: they chose to place
    the call and answer for it (`staff_call`);
  * a number with a documented `consent_ref` may be called;
  * otherwise (automated callers) ONLY the business's own listed main line
    (from Google Places) may be called - never an enriched contact phone, whose line type is
    unknown and may be a personal mobile;
  * EU numbers additionally need consent (no legitimate-interest assessment
    is recorded anywhere yet).

This is a technical safeguard, not legal advice - have counsel review it
before live US/Canada calling.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select

from neocortex.db.models import CallTask
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.db.session import Database
from neocortex.voice.phone import to_e164

_CANADA_AREA_CODES = frozenset(
    "204 226 236 249 250 263 289 306 343 365 367 368 382 403 416 418 428 431 "
    "437 438 450 468 474 506 514 519 548 579 581 584 587 604 613 639 647 672 "
    "683 705 709 742 778 780 782 807 819 825 867 873 879 902 905 942".split()
)
_EU_CALLING_CODES = (
    "30 31 32 33 34 36 39 40 43 45 46 48 49 351 352 353 356 357 358 359 370 "
    "371 372 385 386 420 421".split()
)


def classify_market(e164: str) -> str:
    """`US`, `CA`, `UK`, `EU` or `OTHER` from an E.164 number."""
    digits = e164.lstrip("+")
    if digits.startswith("1") and len(digits) == 11:
        return "CA" if digits[1:4] in _CANADA_AREA_CODES else "US"
    if digits.startswith("44"):
        return "UK"
    if any(digits.startswith(code) for code in _EU_CALLING_CODES):
        return "EU"
    return "OTHER"


# ISO-2 -> international calling code, for turning Google Places' national-format
# numbers into E.164. Only countries we operate in; anything else stays unresolved.
_CALLING_CODES = {
    "US": "1", "CA": "1", "GB": "44", "UK": "44", "IE": "353", "DE": "49",
    "FR": "33", "ES": "34", "IT": "39", "NL": "31", "BE": "32", "AT": "43",
    "SE": "46", "DK": "45", "FI": "358", "PL": "48", "PT": "351", "BD": "880",
}


def national_to_e164(raw: str, country_iso2: str = "") -> str:
    """E.164 for a stored phone, or `""` when the country cannot be resolved.
    Numbers already carrying a `+`/`00` prefix are normalised as-is."""
    text = (raw or "").strip()
    if not text:
        return ""
    parsed = to_e164(text)
    if parsed["ok"]:
        return parsed["phone"]
    code = _CALLING_CODES.get((country_iso2 or "").strip().upper())
    digits = re.sub(r"\D", "", text)
    if not code or not digits:
        return ""
    if code == "1":
        if len(digits) == 11 and digits.startswith("1"):
            digits = digits[1:]
        if len(digits) != 10:
            return ""
    else:
        digits = digits.lstrip("0")
    rebuilt = to_e164(f"+{code}{digits}")
    return rebuilt["phone"] if rebuilt["ok"] else ""


def is_business_main_line(e164: str, business_phone: str, country: str = "") -> bool:
    """Google Places stores `nationalPhoneNumber` (no country code), so resolve
    it with the business's country and require the very same number. A tail
    match would accept a same-digits number in another country."""
    listed = national_to_e164(business_phone, country)
    return bool(listed) and listed == e164


@dataclass(frozen=True)
class CallDecision:
    allowed: bool
    market: str
    basis: str  # "staff" | "consent" | "business_main_line" | "" when denied
    reason: str = ""


def decide_call(
    e164: str,
    *,
    business_phone: str = "",
    business_country: str = "",
    consent_ref: str = "",
    suppressed: bool = False,
    staff_call: bool = False,
) -> CallDecision:
    market = classify_market(e164)
    if suppressed:
        return CallDecision(False, market, "", "number is on the suppression list")
    if consent_ref.strip():
        return CallDecision(True, market, "consent")
    if staff_call:
        return CallDecision(True, market, "staff")
    if market == "EU":
        return CallDecision(
            False,
            market,
            "",
            "EU numbers need documented consent (consent_ref); no "
            "legitimate-interest assessment is recorded",
        )
    if business_phone and is_business_main_line(
        e164, business_phone, business_country
    ):
        return CallDecision(True, market, "business_main_line")
    return CallDecision(
        False,
        market,
        "",
        "not the business's listed main line and no consent_ref on file; "
        "AI calls to other numbers (possible mobiles) need documented consent",
    )


async def can_ai_call(
    db: Any,
    *,
    phone: str,
    business_id: str = "",
    consent_ref: str = "",
    staff_call: bool = False,
) -> CallDecision:
    """Resolve suppression + business context from D1 and decide."""
    parsed = to_e164(phone)
    if not parsed["ok"]:
        return CallDecision(False, "OTHER", "", parsed["error"])
    e164 = parsed["phone"]
    database = db if isinstance(db, Database) else Database(db)

    if not business_id or not consent_ref:
        # A redial/dial carries no business context: reuse the one recorded on
        # the most recent task for this number (that task passed this gate).
        with database.session() as session:
            prior = session.execute(
                select(CallTask.business_id, CallTask.consent_ref)
                .where(
                    CallTask.phone == e164,
                    or_(CallTask.business_id != "", CallTask.consent_ref != ""),
                )
                .order_by(CallTask.created_at.desc())
                .limit(1)
            ).first()
        if prior:
            business_id = business_id or str(prior.business_id or "")
            consent_ref = consent_ref or str(prior.consent_ref or "")

    business_phone = business_country = ""
    if business_id:
        business = await BusinessesRepo(db).get(business_id)
        business_phone = str((business or {}).get("phone") or "")
        business_country = str((business or {}).get("country") or "")

    suppressed = await SuppressionsRepo(db).is_suppressed("phone", e164)
    return decide_call(
        e164,
        business_phone=business_phone,
        business_country=business_country,
        consent_ref=consent_ref,
        suppressed=suppressed,
        staff_call=staff_call,
    )


# Unmistakable whatever outcome the agent picked.
_REMOVAL_PHRASES = (
    "remove me", "requested removal", "do not call", "don't call", "dont call",
    "stop calling", "take me off",
)
# Ambiguous alone ("junk removal"), so only trusted on a refusal.
_REFUSAL_PHRASES = ("removal", "dnc")


def is_removal_request(outcome: str, reason: str) -> bool:
    """Whether a finished call ended with the lead asking not to be called
    again (Jake ends such calls with `not_interested` / `requested removal`)."""
    text = (reason or "").lower().replace("\u2019", "'")
    phrases = _REMOVAL_PHRASES
    if (outcome or "").strip().lower() == "not_interested":
        phrases += _REFUSAL_PHRASES
    return any(phrase in text for phrase in phrases)


class CallBlockedError(ValueError):
    """Raised when the compliance gate refuses an outbound call."""

    def __init__(self, decision: CallDecision) -> None:
        super().__init__(f"Call blocked ({decision.market}): {decision.reason}")
        self.decision = decision


async def assert_can_ai_call(env: Any, **kwargs: Any) -> CallDecision:
    decision = await can_ai_call(Database(env.DB), **kwargs)
    if not decision.allowed:
        raise CallBlockedError(decision)
    return decision
