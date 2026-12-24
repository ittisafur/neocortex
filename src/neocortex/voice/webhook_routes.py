"""HTTP routes for Zadarma webhooks + desk Resend notify.

Owned paths:
  GET|POST /webhooks/zadarma
  POST     /api/notify
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request
from starlette.responses import Response

from neocortex.api.deps import get_db, get_env, json_body
from neocortex.api.errors import ApiError, ErrorStyle, domain_router
from neocortex.api.responses import json_response
from neocortex.auth.cookies import parse_cookie_header
from neocortex.auth.sessions import is_expired
from neocortex.db.repos.error_logs import ErrorLogsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.obs import error_text
from neocortex.voice.notify import is_superadmin, send_desk_email
from neocortex.voice.schemas import NotifyBody
from neocortex.voice.zadarma import handle_zadarma_webhook

_SESSION_COOKIE = "session"
_DETAIL = ErrorStyle(shape="detail")
_NOTIFY_BODY = ErrorStyle(shape="detail", non_object="invalid")

router = domain_router(errors=_DETAIL)
notify_router = domain_router(errors=_NOTIFY_BODY)


def _fail(detail: str, status: int = 400) -> None:
    raise ApiError(status, {"detail": detail})


def _cookie(request: Request, name: str) -> str | None:
    header_value = request.headers.get("cookie") or request.headers.get("Cookie")
    return parse_cookie_header(header_value).get(name)


async def _desk_user(request: Request, db: Any) -> dict[str, Any] | None:
    """Resolve the desk session user, or None if unauthenticated."""
    token = _cookie(request, _SESSION_COOKIE)
    if not token:
        return None
    session = await SessionsRepo(db).get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return None
    return await UsersRepo(db).get_by_id(session["user_id"])


async def require_notify_superadmin(
    request: Request, db: Any = Depends(get_db)
) -> dict[str, Any]:
    user = await _desk_user(request, db)
    if not user:
        _fail("unauthorized", 401)
    if not is_superadmin(user.get("role")):
        _fail("forbidden", 403)
    return user


@router.api_route("/webhooks/zadarma", methods=["GET", "POST"])
async def zadarma_webhook(request: Request) -> Response:
    return await handle_zadarma_webhook(request, get_env(request))


@notify_router.post("/api/notify")
async def notify(
    request: Request,
    _: dict[str, Any] = Depends(require_notify_superadmin),
    body: NotifyBody = json_body(NotifyBody, style=_NOTIFY_BODY),
    db: Any = Depends(get_db),
) -> Response:
    payload: dict[str, Any] = {
        "subject": str(body.subject).strip(),
        "text": body.text,
    }
    if body.to is not None:
        payload["to"] = body.to

    try:
        sent = await send_desk_email(get_env(request), payload)
        await ErrorLogsRepo(db).create(
            source="worker",
            message=f"Notify sent: {payload['subject']}",
            detail=f"id={sent.get('id') or ''}",
            level="info",
        )
        return json_response({"ok": True, "id": sent.get("id") or ""})
    except Exception as err:
        _fail(f"Notify failed: {error_text(err)}", 502)


router.include_router(notify_router)
