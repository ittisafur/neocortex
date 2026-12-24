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
import re
from datetime import datetime, timezone
from typing import Any

from workers import Response

from neocortex.db.d1 import D1
from neocortex.obs import log_event
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo, public_user

from .cookies import build_set_cookie, parse_cookie_header
from .middleware import bearer_token, require_admin_session
from .password import hash_password, verify_password
from .rate_limit import login_email_allowed, login_ip_allowed, seed_ip_allowed
from .roles import (
    ALL_ROLES,
    ROLE_DEMO,
    ROLE_OPERATOR,
    ROLE_ADMIN,
    ROLE_SUPERADMIN,
    demo_expires_at_iso,
    is_demo_expired,
    is_reserved_superadmin_email,
    normalize_email,
)
from .sessions import SESSION_MAX_AGE_SECONDS, generate_token, is_expired, new_expiry

_DEFAULT_SEED_EMAIL = "admin@neocortex.local"
_SESSION_COOKIE = "session"
_USER_ID_RE = re.compile(r"^/api/auth/users/([^/]+)$")
_RATE_LIMIT_ERROR = "too many login attempts, try again in a minute"


def _json_response(
    body: dict[str, Any],
    status: int = 200,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    headers = {"content-type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    return Response(json.dumps(body), status=status, headers=headers)


def _rate_limited_response() -> Response:
    return _json_response(
        {"ok": False, "error": _RATE_LIMIT_ERROR},
        status=429,
        extra_headers={"Retry-After": "60"},
    )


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

    if path == "/api/auth/users" and method == "GET":
        return await _handle_list_users(request, env)

    if path == "/api/auth/users" and method == "POST":
        return await _handle_create_user(request, env)

    # Alias: POST /api/auth/demo-users → create with role=demo
    if path == "/api/auth/demo-users" and method == "POST":
        return await _handle_create_user(request, env, force_role=ROLE_DEMO)

    match = _USER_ID_RE.match(path)
    if match and method == "DELETE":
        return await _handle_delete_user(request, env, match.group(1))

    return None


async def _handle_seed(request: Any, env: Any) -> Response:
    if not await seed_ip_allowed(request, env):
        return _rate_limited_response()

    password = getattr(env, "SEED_ADMIN_PASSWORD", None) or ""
    if not password:
        return _json_response(
            {"ok": False, "error": "SEED_ADMIN_PASSWORD not configured"},
            status=503,
        )

    bearer = bearer_token(request)
    if not bearer or not hmac.compare_digest(bearer, password):
        return _json_response({"ok": False, "error": "unauthorized"}, status=401)

    users = UsersRepo(D1(env.DB))
    email = normalize_email(getattr(env, "SEED_ADMIN_EMAIL", None) or _DEFAULT_SEED_EMAIL)
    pw_hash = await hash_password(password)
    # The one place the reserved address maps to a role: this endpoint is
    # authenticated by the operator-held SEED_ADMIN_PASSWORD, so the
    # configured SEED_ADMIN_EMAIL is trusted. Everywhere else authorization
    # reads the stored role (see roles.is_superadmin).
    role = ROLE_SUPERADMIN if is_reserved_superadmin_email(email) else ROLE_ADMIN

    existing = await users.get_by_email(email)
    if existing is None:
        await users.create(
            email=email,
            name="Admin",
            password_hash=pw_hash,
            role=role,
        )
        return _json_response({"ok": True, "seeded": True})

    if role == ROLE_SUPERADMIN and existing.get("email") != email:
        # A case/whitespace look-alike of the reserved address (e.g. created
        # before emails were normalized). Never promote or re-key it.
        log_event(
            "auth_seed_reserved_email_conflict",
            user_id=existing.get("id"),
            stored_role=existing.get("role"),
        )
        return _json_response(
            {"ok": False, "error": "seed email conflicts with an existing look-alike account"},
            status=409,
        )

    if role == ROLE_SUPERADMIN and existing.get("role") != ROLE_SUPERADMIN:
        await users.set_role(existing["id"], ROLE_SUPERADMIN)

    # Keep smoke/login aligned when SEED_ADMIN_PASSWORD is rotated remotely.
    # Only write (and thereby revoke sessions) when the password really changed,
    # so routine smoke runs don't log the admin out.
    if await verify_password(password, existing.get("password_hash") or ""):
        return _json_response({"ok": True, "seeded": False, "password_synced": False})
    await users.set_password_hash(existing["id"], pw_hash)
    return _json_response({"ok": True, "seeded": False, "password_synced": True})


async def _handle_login(request: Any, env: Any) -> Response:
    if not await login_ip_allowed(request, env):
        return _rate_limited_response()

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    raw_email = (body or {}).get("email")
    email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
    password = (body or {}).get("password")
    if not email or not password:
        return _json_response({"ok": False, "error": "email and password required"}, status=400)

    if not await login_email_allowed(env, email):
        return _rate_limited_response()

    db = D1(env.DB)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)

    user = await users.get_by_email(email)
    if not user or not await verify_password(password, user["password_hash"]):
        return _json_response({"ok": False, "error": "invalid credentials"}, status=401)

    if is_demo_expired(user):
        await users.delete_by_id(user["id"])
        return _json_response({"ok": False, "error": "demo_expired"}, status=403)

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
        {"ok": True, "user": public_user(user)},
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

    if is_demo_expired(user):
        await users.delete_by_id(user["id"])
        return _json_response({"ok": False, "error": "demo_expired"}, status=403)

    return _json_response({"ok": True, "user": public_user(user)})


async def _handle_list_users(request: Any, env: Any) -> Response:
    admin, err = await require_admin_session(request, env)
    if err is not None:
        return err
    assert admin is not None

    rows = await UsersRepo(D1(env.DB)).list_all()
    return _json_response({"ok": True, "users": [public_user(u) for u in rows]})


async def _handle_create_user(
    request: Any, env: Any, *, force_role: str | None = None
) -> Response:
    admin, err = await require_admin_session(request, env)
    if err is not None:
        return err
    assert admin is not None

    try:
        body = await _read_json_body(request)
    except (ValueError, TypeError):
        return _json_response({"ok": False, "error": "invalid json body"}, status=400)

    body = body or {}
    raw_email = body.get("email")
    email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
    password = body.get("password")
    name = body.get("name") or ""
    role = force_role or body.get("role") or ROLE_OPERATOR

    if not email:
        return _json_response({"ok": False, "error": "email required"}, status=400)
    if not password or not isinstance(password, str):
        return _json_response({"ok": False, "error": "password required"}, status=400)
    if not isinstance(name, str):
        return _json_response({"ok": False, "error": "name must be a string"}, status=400)
    if role not in ALL_ROLES:
        return _json_response({"ok": False, "error": "invalid role"}, status=400)
    caller_is_superadmin = admin.get("role") == ROLE_SUPERADMIN
    # Only a superadmin may mint a superadmin, or claim the reserved owner
    # address (in any letter case) — even with a lesser role.
    if not caller_is_superadmin and (
        role == ROLE_SUPERADMIN or is_reserved_superadmin_email(email)
    ):
        return _json_response({"ok": False, "error": "forbidden"}, status=403)

    users = UsersRepo(D1(env.DB))
    if await users.get_by_email(email):
        return _json_response({"ok": False, "error": "email already exists"}, status=409)

    expires_at = (
        demo_expires_at_iso(datetime.now(timezone.utc).isoformat())
        if role == ROLE_DEMO
        else ""
    )

    await users.create(
        email=email,
        name=name,
        password_hash=await hash_password(password),
        role=role,
        expires_at=expires_at,
    )
    created = await users.get_by_email(email)
    assert created is not None
    return _json_response({"ok": True, "user": public_user(created)}, status=201)


async def _handle_delete_user(request: Any, env: Any, user_id: str) -> Response:
    admin, err = await require_admin_session(request, env)
    if err is not None:
        return err
    assert admin is not None

    if user_id == admin["id"]:
        return _json_response({"ok": False, "error": "cannot delete self"}, status=400)

    users = UsersRepo(D1(env.DB))
    target = await users.get_by_id(user_id)
    if not target:
        return _json_response({"ok": False, "error": "not found"}, status=404)

    if target.get("role") == ROLE_SUPERADMIN and admin.get("role") != ROLE_SUPERADMIN:
        return _json_response({"ok": False, "error": "forbidden"}, status=403)

    await users.delete_by_id(user_id)
    return _json_response({"ok": True})
