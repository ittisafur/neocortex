"""HTTP operator/machine auth helpers for Worker route modules.

May import neocortex.db.d1 and workers.Response (same cold-start class as routes.py).
"""

from __future__ import annotations

import json
from typing import Any

from workers import Response

from neocortex.auth.cookies import parse_cookie_header
from neocortex.auth.sessions import is_expired
from neocortex.db.d1 import D1
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo

SESSION_COOKIE = "session"


def _unauthorized() -> Response:
    return Response(
        json.dumps({"error": "unauthorized"}),
        status=401,
        headers={"content-type": "application/json"},
    )


def bearer_token(request: Any) -> str:
    headers = getattr(request, "headers", None)
    header = headers.get("authorization") if headers and hasattr(headers, "get") else None
    if not header or not isinstance(header, str):
        return ""
    if header.startswith("Bearer "):
        return header[7:].strip()
    return ""


def machine_auth_ok(request: Any, env: Any) -> bool:
    token = bearer_token(request)
    if not token:
        return False
    allowed = [
        t
        for t in (
            getattr(env, "SCOUT_API_TOKEN", None) or "",
            getattr(env, "AGENT_API_TOKEN", None) or "",
        )
        if t
    ]
    return token in allowed


async def desk_session_user(request: Any, env: Any) -> dict[str, Any] | None:
    headers = getattr(request, "headers", None)
    cookie_header = headers.get("cookie") if headers and hasattr(headers, "get") else None
    token = parse_cookie_header(cookie_header).get(SESSION_COOKIE)
    if not token:
        return None
    db = D1(env.DB)
    session = await SessionsRepo(db).get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return None
    return await UsersRepo(db).get_by_id(session["user_id"])


async def require_operator_auth(request: Any, env: Any) -> Response | None:
    """Return 401 Response unless machine Bearer or valid session cookie; else None."""
    if machine_auth_ok(request, env):
        return None
    user = await desk_session_user(request, env)
    if user:
        return None
    return _unauthorized()
