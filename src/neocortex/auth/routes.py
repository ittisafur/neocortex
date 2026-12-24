"""Auth HTTP routes."""

from __future__ import annotations

import hmac
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.responses import Response

from neocortex.api.deps import get_env, get_settings, json_body, require_admin
from neocortex.api.errors import ErrorStyle, _load_json_body, domain_router
from neocortex.api.responses import json_response
from neocortex.auth.schemas import CreateUserBody, DemoUserBody, LoginBody
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo, public_user
from neocortex.db.session import Database
from neocortex.obs import log_event

from .cookies import build_set_cookie, parse_cookie_header
from .middleware import bearer_token
from .password import DUMMY_PASSWORD_HASH, hash_password, verify_password
from .rate_limit import login_email_allowed, login_ip_allowed, seed_ip_allowed
from .roles import (
    ROLE_ADMIN,
    ROLE_DEMO,
    ROLE_OPERATOR,
    ROLE_SUPERADMIN,
    demo_expires_at_iso,
    is_demo_expired,
    is_reserved_superadmin_email,
    normalize_email,
)
from .sessions import SESSION_MAX_AGE_SECONDS, generate_token, is_expired, new_expiry

_SESSION_COOKIE = "session"
_USER_ID_RE = re.compile(r"^/api/auth/users/([^/]+)$")
_RATE_LIMIT_ERROR = "too many login attempts, try again in a minute"
_AUTH_ERRORS = ErrorStyle(shape="ok_error")

router = domain_router(errors=_AUTH_ERRORS)
_admin_router = domain_router(errors=_AUTH_ERRORS, auth=require_admin)


def _rate_limited_response() -> Response:
    return json_response(
        {"ok": False, "error": _RATE_LIMIT_ERROR},
        status=429,
        headers={"Retry-After": "60"},
    )


def _db(request: Request) -> Database:
    return Database(get_env(request).DB)


def _get_cookie(request: Any, name: str) -> str | None:
    headers = getattr(request, "headers", None)
    header_value = headers.get("cookie") if headers else None
    return parse_cookie_header(header_value).get(name)


def _validate(model: type, data: Any):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc


@router.post("/api/auth/seed")
async def seed_admin(request: Request) -> Response:
    env = get_env(request)
    if not await seed_ip_allowed(request, env):
        return _rate_limited_response()

    settings = get_settings(request)
    password = settings.SEED_ADMIN_PASSWORD.get_secret_value()
    if not password:
        return json_response(
            {"ok": False, "error": "SEED_ADMIN_PASSWORD not configured"},
            status=503,
        )

    bearer = bearer_token(request)
    if not bearer or not hmac.compare_digest(bearer, password):
        return json_response({"ok": False, "error": "unauthorized"}, status=401)

    users = UsersRepo(_db(request))
    email = normalize_email(settings.SEED_ADMIN_EMAIL)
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
        return json_response({"ok": True, "seeded": True})

    if role == ROLE_SUPERADMIN and existing.get("email") != email:
        # A case/whitespace look-alike of the reserved address (e.g. created
        # before emails were normalized). Never promote or re-key it.
        log_event(
            "auth_seed_reserved_email_conflict",
            user_id=existing.get("id"),
            stored_role=existing.get("role"),
        )
        return json_response(
            {"ok": False, "error": "seed email conflicts with an existing look-alike account"},
            status=409,
        )

    if role == ROLE_SUPERADMIN and existing.get("role") != ROLE_SUPERADMIN:
        await users.set_role(existing["id"], ROLE_SUPERADMIN)

    # Keep smoke/login aligned when SEED_ADMIN_PASSWORD is rotated remotely.
    # Only write (and thereby revoke sessions) when the password really changed,
    # so routine smoke runs don't log the admin out.
    if await verify_password(password, existing.get("password_hash") or ""):
        return json_response({"ok": True, "seeded": False, "password_synced": False})
    await users.set_password_hash(existing["id"], pw_hash)
    return json_response({"ok": True, "seeded": False, "password_synced": True})


@router.post("/api/auth/login")
async def login(request: Request) -> Response:
    env = get_env(request)
    if not await login_ip_allowed(request, env):
        return _rate_limited_response()

    await _load_json_body(request, _AUTH_ERRORS)
    body = _validate(LoginBody, request._json)

    raw_email = body.email
    email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
    password = body.password

    if not await login_email_allowed(env, email):
        return _rate_limited_response()

    db = _db(request)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)

    user = await users.get_by_email(email)
    stored = user["password_hash"] if user else DUMMY_PASSWORD_HASH
    password_ok = await verify_password(password, stored)
    if not user or not password_ok:
        return json_response({"ok": False, "error": "invalid credentials"}, status=401)

    if is_demo_expired(user):
        await users.delete_by_id(user["id"])
        return json_response({"ok": False, "error": "demo_expired"}, status=403)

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
    return json_response(
        {"ok": True, "user": public_user(user)},
        headers={"set-cookie": set_cookie},
    )


@router.post("/api/auth/logout")
async def logout(request: Request) -> Response:
    token = _get_cookie(request, _SESSION_COOKIE)
    if token:
        sessions = SessionsRepo(_db(request))
        await sessions.delete_by_token(token)

    clear_cookie = build_set_cookie(_SESSION_COOKIE, "", 0)
    return json_response({"ok": True}, headers={"set-cookie": clear_cookie})


@router.get("/api/auth/me")
async def me(request: Request) -> Response:
    token = _get_cookie(request, _SESSION_COOKIE)
    if not token:
        return json_response({"ok": False, "error": "not authenticated"}, status=401)

    db = _db(request)
    sessions = SessionsRepo(db)
    users = UsersRepo(db)

    session = await sessions.get_by_token(token)
    if not session or is_expired(session["expires_at"]):
        return json_response({"ok": False, "error": "not authenticated"}, status=401)

    user = await users.get_by_id(session["user_id"])
    if not user:
        return json_response({"ok": False, "error": "not authenticated"}, status=401)

    if is_demo_expired(user):
        await users.delete_by_id(user["id"])
        return json_response({"ok": False, "error": "demo_expired"}, status=403)

    return json_response({"ok": True, "user": public_user(user)})


@_admin_router.get("/api/auth/users")
async def list_users(request: Request) -> Response:
    rows = await UsersRepo(_db(request)).list_all()
    return json_response({"ok": True, "users": [public_user(u) for u in rows]})


async def _create_user(
    request: Request, body: CreateUserBody | DemoUserBody, admin: dict[str, Any], *, force_role: str | None
) -> Response:
    raw_email = body.email
    email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
    password = body.password
    name = body.name or ""
    role = force_role or body.role or ROLE_OPERATOR

    caller_is_superadmin = admin.get("role") == ROLE_SUPERADMIN
    # Only a superadmin may mint a superadmin, or claim the reserved owner
    # address (in any letter case) — even with a lesser role.
    if not caller_is_superadmin and (
        role == ROLE_SUPERADMIN or is_reserved_superadmin_email(email)
    ):
        return json_response({"ok": False, "error": "forbidden"}, status=403)

    users = UsersRepo(_db(request))
    if await users.get_by_email(email):
        return json_response({"ok": False, "error": "email already exists"}, status=409)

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
    return json_response({"ok": True, "user": public_user(created)}, status=201)


@_admin_router.post("/api/auth/users")
async def create_user(
    request: Request,
    admin: dict = Depends(require_admin),
    body: CreateUserBody = json_body(CreateUserBody),
) -> Response:
    return await _create_user(request, body, admin, force_role=None)


@_admin_router.post("/api/auth/demo-users")
async def create_demo_user(
    request: Request,
    admin: dict = Depends(require_admin),
    body: DemoUserBody = json_body(DemoUserBody),
) -> Response:
    return await _create_user(request, body, admin, force_role=ROLE_DEMO)


@_admin_router.delete("/api/auth/users/{user_id}")
async def delete_user(
    request: Request,
    user_id: str,
    admin: dict = Depends(require_admin),
) -> Response:
    raw_path = request.scope.get("path") or request.url.path
    match = _USER_ID_RE.match(raw_path)
    if match:
        user_id = match.group(1)

    if user_id == admin["id"]:
        return json_response({"ok": False, "error": "cannot delete self"}, status=400)

    users = UsersRepo(_db(request))
    target = await users.get_by_id(user_id)
    if not target:
        return json_response({"ok": False, "error": "not found"}, status=404)

    if target.get("role") == ROLE_SUPERADMIN and admin.get("role") != ROLE_SUPERADMIN:
        return json_response({"ok": False, "error": "forbidden"}, status=403)

    await users.delete_by_id(user_id)
    return json_response({"ok": True})


router.include_router(_admin_router)
