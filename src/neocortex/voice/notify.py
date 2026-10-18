"""Desk email notify via Resend HTTP API.

Port of `sales-agent/src/notify.ts`. Uses `workers.fetch` (never httpx).
"""

from __future__ import annotations

import json
from typing import Any

from workers import fetch

SUPERADMIN_EMAIL = "me@ittisafur.com"
_DEFAULT_FROM = "Neocortex Sales <sales-agent@ittisafur.com>"
_RESEND_URL = "https://api.resend.com/emails"


def is_superadmin(email: str | None = None, role: str | None = None) -> bool:
    """Match sales-agent `auth/roles.isSuperadmin`."""
    if role == "superadmin":
        return True
    return str(email or "").strip().lower() == SUPERADMIN_EMAIL


async def send_desk_email(env: Any, input: dict[str, Any]) -> dict[str, str]:
    """Send a plain-text desk email. Returns `{id}` from Resend.

    `input` keys: optional `to` (str | list[str]), required `subject`, `text`.
    Missing `to` falls back to `SUPERADMIN_EMAIL`.
    """
    key = getattr(env, "RESEND_API_KEY", "") or ""
    if not key:
        raise RuntimeError("RESEND_API_KEY is not set")
    from_addr = getattr(env, "RESEND_FROM", "") or _DEFAULT_FROM

    raw_to = input.get("to")
    if isinstance(raw_to, list):
        to_list = [str(a) for a in raw_to]
    elif raw_to:
        to_list = [str(raw_to)]
    else:
        to_list = []
    recipients = [a.strip() for a in (to_list or [SUPERADMIN_EMAIL]) if str(a).strip()]
    if not recipients:
        raise RuntimeError("no recipients")

    subject = str(input.get("subject") or "").strip()
    text = str(input.get("text") or "")
    if not subject:
        raise RuntimeError("subject required")
    if not text:
        raise RuntimeError("text required")

    res = await fetch(
        _RESEND_URL,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "content-type": "application/json",
        },
        body=json.dumps(
            {
                "from": from_addr,
                "to": recipients,
                "subject": subject,
                "text": text,
            }
        ),
    )
    status = int(res.status)
    payload: Any
    try:
        payload = await res.json()
    except Exception:
        payload = {}
    if not (200 <= status < 300):
        message = ""
        if isinstance(payload, dict):
            message = str(payload.get("message") or payload.get("error") or "")
        raise RuntimeError(message or f"Resend HTTP {status}")
    email_id = ""
    if isinstance(payload, dict):
        email_id = str(payload.get("id") or "")
    return {"id": email_id}
