"""HTTP routes for Zadarma webhooks + desk Resend notify.

Owned paths:
  GET|POST /webhooks/zadarma
  POST     /api/notify

`async def handle(request, env, path, method) -> Response | None` matches
the hand-rolled dispatch convention in `src/entry.py`.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from workers import Response

from neocortex.auth.cookies import parse_cookie_header
from neocortex.auth.sessions import is_expired
from neocortex.db.d1 import D1
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.voice.notify import is_superadmin, send_desk_email
from neocortex.voice.zadarma import handle_zadarma_webhook

_SESSION_COOKIE = "session"


def _json_response(body: dict[str, Any], status: int = 200) -> Response:
    return Response(
        json.dumps(body),
        status=status,
        headers={"content-type": "application/json"},
    )


def _fail(detail: str, status: int = 400) -> Response:
    return _json_response({"detail": detail}, status=status)


async def _read_json(request: Any) -> dict[str, Any] | None:
    try:
        json_method = getattr(request, "json", None)
        if callable(json_method):
            body = await json_method()
        else:
            body = json.loads(await request.text())
    except (ValueError, TypeError):
        return None
    return body if isinstance(body, dict) else None


def _cookie(request: Any, name: str) -> str | None:
    headers = getattr(request, "headers", None)
    if headers is None:
        return None
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    header_value = getter("cookie") or getter("Cookie")
    return parse_cookie_header(header_value).get(name)


async def _desk_user(request: Any, env: Any) -> dict[str, Any] | None:
    """Resolve the desk session user, or None if unauthenticated."""
    token = _cookie(request, _SESSION_COOKIE)
    if not token:
        return None
    db_binding = getattr(env, "DB", None)
    if db_binding is None:
        return None
    db = D1(db_binding)
    session = await SessionsRepo(db).get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return None
    user = await UsersRepo(db).get_by_id(session["user_id"])
    return user


async def _handle_notify(request: Any, env: Any) -> Response:
    user = await _desk_user(request, env)
    if not user:
        return _fail("unauthorized", 401)
    email = user.get("email") or ""
    role = user.get("role") or ""
    if not is_superadmin(email, role):
        return _fail("forbidden", 403)

    body = await _read_json(request)
    if body is None:
        return _fail("invalid json body")
    subject = body.get("subject")
    text = body.get("text")
    if not isinstance(subject, str) or not subject.strip():
        return _fail("subject required")
    if not isinstance(text, str) or not text.strip():
        return _fail("text required")
    to = body.get("to")
    if to is not None and not isinstance(to, (str, list)):
        return _fail("invalid to")

    payload: dict[str, Any] = {"subject": subject.strip(), "text": text}
    if to is not None:
        payload["to"] = to

    try:
        sent = await send_desk_email(env, payload)
        db_binding = getattr(env, "DB", None)
        if db_binding is not None:
            await ErrorLogsRepo(D1(db_binding)).create(
                source="worker",
                message=f"Notify sent: {payload['subject']}",
                detail=f"id={sent.get('id') or ''}",
                level="info",
            )
        return _json_response({"ok": True, "id": sent.get("id") or ""})
    except Exception as err:
        return _fail(f"Notify failed: {err}", 502)


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Dispatch voice webhook / notify routes; None if not owned."""
    # Normalize in case a caller passed a full URL as path.
    if "://" in path:
        path = urlparse(path).path

    if path == "/webhooks/zadarma" and method in ("GET", "POST"):
        return await handle_zadarma_webhook(request, env)

    if path == "/api/notify" and method == "POST":
        return await _handle_notify(request, env)

    return None
