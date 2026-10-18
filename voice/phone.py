from __future__ import annotations

import re
from typing import Optional

COUNTRY_CODE_ERROR = "Phone must include a country code, e.g. +15551234567"
E164_ERROR = "Phone must be E.164, e.g. +15551234567"

_PLUS_PREFIX = re.compile(r"^[^\d]*[+＋]")


def to_e164(raw: Optional[str]) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Phone is required")
    if text.lower().startswith("tel:"):
        text = text[4:].strip()
    has_plus = bool(_PLUS_PREFIX.match(text))
    digits = "".join(ch for ch in text if ch.isdigit())
    if not has_plus:
        if digits.startswith("00"):
            digits = digits[2:]
        else:
            raise ValueError(COUNTRY_CODE_ERROR)
    if len(digits) < 8 or len(digits) > 15:
        raise ValueError(E164_ERROR)
    return f"+{digits}"


def try_e164(raw: Optional[str]) -> Optional[str]:
    try:
        return to_e164(raw)
    except ValueError:
        return None
