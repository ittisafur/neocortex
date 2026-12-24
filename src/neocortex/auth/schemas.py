"""HTTP request models for `/api/auth/*`."""

from __future__ import annotations

from typing import Any

from pydantic import model_validator

from neocortex.auth.roles import ALL_ROLES, ROLE_DEMO, ROLE_OPERATOR, normalize_email
from neocortex.schemas import StrictInput


class LoginBody(StrictInput):
    email: Any = None
    password: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw_email = data.get("email")
        email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
        password = data.get("password")
        if not email or not isinstance(password, str) or not password:
            raise ValueError("email and password required")
        return data


def _create_user_checks(data: Any, *, force_role: str | None) -> Any:
    if not isinstance(data, dict):
        return data
    raw_email = data.get("email")
    email = normalize_email(raw_email) if isinstance(raw_email, str) else ""
    password = data.get("password")
    name = data.get("name") or ""
    role = force_role or data.get("role") or ROLE_OPERATOR
    if not email:
        raise ValueError("email required")
    if not password or not isinstance(password, str):
        raise ValueError("password required")
    if not isinstance(name, str):
        raise ValueError("name must be a string")
    if role not in ALL_ROLES:
        raise ValueError("invalid role")
    return data


class CreateUserBody(StrictInput):
    email: Any = None
    password: Any = None
    name: Any = None
    role: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        return _create_user_checks(data, force_role=None)


class DemoUserBody(StrictInput):
    email: Any = None
    password: Any = None
    name: Any = None
    role: Any = None

    @model_validator(mode="before")
    @classmethod
    def old_order(cls, data: Any) -> Any:
        return _create_user_checks(data, force_role=ROLE_DEMO)
