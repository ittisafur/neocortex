"""E.164 phone normalization — port of sales-agent `src/phone.ts`."""

from __future__ import annotations

import re
from typing import Any

_COUNTRY_CODE_ERROR = "Phone must include a country code, e.g. +15551234567"
_E164_ERROR = "Phone must be E.164, e.g. +15551234567"
_TRUNK_ZERO = re.compile(r"\(\s*0\s*\)")
_HAS_PLUS = re.compile(r"^[^\d]*[+＋]")


def to_e164(raw: Any) -> dict[str, Any]:
    """Strict E.164 parse. Returns `{ok: True, phone}` or `{ok: False, error}`."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return {"ok": False, "error": "Phone is required"}

    text = re.sub(r"^tel:", "", text, flags=re.IGNORECASE).strip()
    has_plus = bool(_HAS_PLUS.match(text))
    # "+44 (0)20 ..." and "+44 20 ..." are the same line; keep one spelling so
    # a suppressed number cannot be dialled through the other.
    if has_plus or text.startswith("00"):
        text = _TRUNK_ZERO.sub("", text)
    digits = re.sub(r"\D", "", text)
    if not has_plus:
        if digits.startswith("00"):
            digits = digits[2:]
        else:
            return {"ok": False, "error": _COUNTRY_CODE_ERROR}
    if len(digits) < 8 or len(digits) > 15:
        return {"ok": False, "error": _E164_ERROR}
    return {"ok": True, "phone": f"+{digits}"}


def to_e164_loose(raw: Any) -> dict[str, Any]:
    """Looser parse for SIP/Zadarma digits (US 10-digit → +1…)."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return {"ok": False, "error": "Phone is required"}
    text = re.sub(r"^tel:", "", text, flags=re.IGNORECASE).strip()
    has_plus = bool(_HAS_PLUS.match(text))
    # "+44 (0)20 ..." and "+44 20 ..." are the same line; keep one spelling so
    # a suppressed number cannot be dialled through the other.
    if has_plus or text.startswith("00"):
        text = _TRUNK_ZERO.sub("", text)
    digits = re.sub(r"\D", "", text)
    if not digits:
        return {"ok": False, "error": _E164_ERROR}
    if not has_plus and digits.startswith("00"):
        digits = digits[2:]
    if not has_plus and len(digits) == 10:
        digits = f"1{digits}"
    if len(digits) < 8 or len(digits) > 15:
        return {"ok": False, "error": _E164_ERROR}
    return {"ok": True, "phone": f"+{digits}"}
