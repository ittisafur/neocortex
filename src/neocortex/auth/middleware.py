"""HTTP operator/machine auth helpers for Worker route modules.

May import Database and workers.Response (same cold-start class as routes.py).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from workers import Response

from neocortex.auth.cookies import parse_cookie_header
from neocortex.auth.roles import is_adminish, is_demo_expired
from neocortex.auth.sessions import is_expired
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.db.session import Database

SESSION_COOKIE = "session"


def _unauthorized() -> Response:
    return Response(
        json.dumps({"error": "unauthorized"}),
        status=401,
        headers={"content-type": "application/json"},
    )


def _demo_expired() -> Response:
    return Response(
        json.dumps({"error": "demo_expired"}),
        status=403,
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


def _database(env: Any) -> Database:
    return Database(env.DB)


async def desk_session_user(request: Any, env: Any) -> dict[str, Any] | None:
    headers = getattr(request, "headers", None)
    cookie_header = headers.get("cookie") if headers and hasattr(headers, "get") else None
    token = parse_cookie_header(cookie_header).get(SESSION_COOKIE)
    if not token:
        return None
    db = _database(env)
    session = await SessionsRepo(db).get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return None
    return await UsersRepo(db).get_by_id(session["user_id"])


async def purge_expired_demo_users(db: Any) -> int:
    """Delete demo users whose expires_at has passed. Returns how many were removed."""
    users = UsersRepo(db)
    expired = await users.list_expired_demos(datetime.now(timezone.utc).isoformat())
    for user in expired:
        await users.delete_by_id(user["id"])
    return len(expired)


async def _reject_if_demo_expired(user: dict[str, Any], env: Any) -> Response | None:
    if not is_demo_expired(user):
        return None
    await UsersRepo(_database(env)).delete_by_id(user["id"])
    return _demo_expired()


async def require_session_user(
    request: Any, env: Any
) -> tuple[dict[str, Any] | None, Response | None]:
    """Resolve a desk session user for quota/ownership checks.

    Machine bearer → (None, None) meaning no user identity.
    Valid session → (user, None). Expired demo → (None, 403). Else (None, 401).
    """
    if machine_auth_ok(request, env):
        return None, None

    user = await desk_session_user(request, env)
    if user is None:
        return None, _unauthorized()
    denied = await _reject_if_demo_expired(user, env)
    if denied is not None:
        return None, denied
    return user, None


async def require_operator_auth(request: Any, env: Any) -> Response | None:
    """Return 401/403 unless machine Bearer or valid session cookie; else None."""
    _, err = await require_session_user(request, env)
    return err


async def require_admin_session(
    request: Any, env: Any
) -> tuple[dict[str, Any] | None, Response | None]:
    """Require a desk session with admin or superadmin role (not machine bearer alone)."""
    user, err = await require_session_user(request, env)
    if err is not None:
        return None, err
    if user is None or not is_adminish(user.get("role")):
        return None, _unauthorized()
    return user, None
