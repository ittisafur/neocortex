"""Auth HTTP routes.

This is the only module in `neocortex.auth` that may import `neocortex.db.d1`
and `workers.Response` — everything else in this package stays pure stdlib
so it's unit-testable outside Pyodide (see `neocortex.auth` package
docstring). This module itself does no request-body/CPU-heavy work at
*import* time, only inside `handle()`, so it doesn't threaten the Worker's
cold-start budget.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

from workers import Response

from neocortex.db.d1 import D1
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo

from .cookies import build_set_cookie, parse_cookie_header
from .password import hash_password, verify_password
from .sessions import SESSION_MAX_AGE_SECONDS, generate_token, is_expired, new_expiry

_DEFAULT_SEED_EMAIL = "admin@neocortex.local"
_SESSION_COOKIE = "session"


def _json_response(
    body: dict[str, Any],
    status: int = 200,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    headers = {"content-type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    return Response(json.dumps(body), status=status, headers=headers)


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    """Strip `password_hash` (and any other internal fields) before returning a user."""
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user.get("name", ""),
        "role": user.get("role", "operator"),
    }


async def _read_json_body(request: Any) -> dict[str, Any]:
    """Parse a JSON request body, tolerant of either Request API shape.

    `workers.Request.json()` (python_modules/workers/request.py) always
    exists and is itself implemented as `json.loads(await self.text())`, but
    we guard with `getattr` per the spec in case a different Request shape
    is ever wired in here.
    """
    json_method = getattr(request, "json", None)
    if callable(json_method):
        return await json_method()
    return json.loads(await request.text())


def _get_cookie(request: Any, name: str) -> str | None:
    headers = getattr(request, "headers", None)
    header_value = headers.get("cookie") if headers else None
    return parse_cookie_header(header_value).get(name)


async def handle(request: Any, env: Any, path: str, method: str) -> Response | None:
    """Handle `/api/auth/*` routes.

    Returns `None` if this module doesn't own `path`, so the caller (e.g.
    `src/entry.py`) can try the next module in its route chain.
    """
    if path == "/api/auth/seed" and method == "POST":
        return await _handle_seed(request, env)

    if path == "/api/auth/login" and method == "POST":
        return await _handle_login(request, env)

    if path == "/api/auth/logout" and method == "POST":
        return await _handle_logout(request, env)

    if path == "/api/auth/me" and method == "GET":
        return await _handle_me(request, env)

    return None


async def _handle_seed(request: Any, env: Any) -> Response:
    password = getattr(env, "SEED_ADMIN_PASSWORD", None) or ""
    if not password:
        return _json_response(
            {"ok": False, "error": "SEED_ADMIN_PASSWORD not configured"},
            status=503,
        )

    headers = getattr(request, "headers", None)
    auth_header = headers.get("authorization") if headers else None
    bearer = ""
    if isinstance(auth_header, str) and auth_header.startswith("Bearer "):
        bearer = auth_header[7:].strip()
    if not bearer or not hmac.compare_digest(bearer, password):
        return _json_response({"ok": False, "error": "unauthorized"}, status=401)

    users = UsersRepo(D1(env.DB))

    if await users.count() > 0:
        return _json_response({"ok": True, "seeded": False})

    email = getattr(env, "SEED_ADMIN_EMAIL", None) or _DEFAULT_SEED_EMAIL

    await users.create(
        email=email,
        name="Admin",
        password_hash=hash_password(password),
        role="admin",
    )
    return _json_response({"ok": True, "seeded": True})


async def _handle_login(request: Any, env: Any) -> Response:
    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    email = (body or {}).get("email")
    password = (body or {}).get("password")
    if not email or not password:
        return _json_response({"ok": False, "error": "email and password required"}, status=400)

    db = D1(env.DB)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)

    user = await users.get_by_email(email)
    if not user or not verify_password(password, user["password_hash"]):
        return _json_response({"ok": False, "error": "invalid credentials"}, status=401)

    token = generate_token()
    headers = getattr(request, "headers", None)
    ip_address = (headers.get("cf-connecting-ip") if headers else None) or ""
    user_agent = (headers.get("user-agent") if headers else None) or ""
    await sessions.create(
        user_id=user["id"],
        token=token,
        expires_at=new_expiry(SESSION_MAX_AGE_SECONDS),
        ip_address=ip_address,
        user_agent=user_agent,
    )

    set_cookie = build_set_cookie(_SESSION_COOKIE, token, SESSION_MAX_AGE_SECONDS)
    return _json_response(
        {"ok": True, "user": _public_user(user)},
        extra_headers={"set-cookie": set_cookie},
    )


async def _handle_logout(request: Any, env: Any) -> Response:
    token = _get_cookie(request, _SESSION_COOKIE)
    if token:
        sessions = SessionsRepo(D1(env.DB))
        await sessions.delete_by_token(token)

    clear_cookie = build_set_cookie(_SESSION_COOKIE, "", 0)
    return _json_response({"ok": True}, extra_headers={"set-cookie": clear_cookie})


async def _handle_me(request: Any, env: Any) -> Response:
    token = _get_cookie(request, _SESSION_COOKIE)
    if not token:
        return _json_response({"ok": False, "error": "not authenticated"}, status=401)

    db = D1(env.DB)
    sessions = SessionsRepo(db)
    users = UsersRepo(db)

    session = await sessions.get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return _json_response({"ok": False, "error": "not authenticated"}, status=401)

    user = await users.get_by_id(session["user_id"])
    if not user:
        return _json_response({"ok": False, "error": "not authenticated"}, status=401)

    return _json_response({"ok": True, "user": _public_user(user)})
