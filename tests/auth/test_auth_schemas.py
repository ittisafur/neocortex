"""Auth HTTP body models: accept what the old handlers accepted, reject the rest."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from neocortex.auth.schemas import CreateUserBody, DemoUserBody, LoginBody


def _message(exc: ValidationError) -> str:
    err = exc.errors()[0]
    ctx = err.get("ctx") or {}
    if "error" in ctx:
        return str(ctx["error"])
    return str(err.get("msg") or "")


def test_login_body_accepts_email_and_password():
    body = LoginBody.model_validate({"email": "  A@B.C ", "password": "x"})
    assert body.email == "  A@B.C "
    assert body.password == "x"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"email": "a@b.c"},
        {"password": "x"},
        {"email": "   ", "password": "x"},
        {"email": "a@b.c", "password": ""},
        {"email": 1, "password": "x"},
        {"email": "a@b.c", "password": 12345},
        {"email": "a@b.c", "password": True},
        {"email": "a@b.c", "password": ["x"]},
    ],
)
def test_login_body_rejects_missing_credentials(payload):
    with pytest.raises(ValidationError) as caught:
        LoginBody.model_validate(payload)
    assert _message(caught.value) == "email and password required"


def test_create_user_accepts_defaults():
    body = CreateUserBody.model_validate({"email": "a@b.c", "password": "pw"})
    assert body.email == "a@b.c"
    assert body.password == "pw"


def test_create_user_rejects_in_old_order():
    with pytest.raises(ValidationError) as caught:
        CreateUserBody.model_validate({})
    assert _message(caught.value) == "email required"

    with pytest.raises(ValidationError) as caught:
        CreateUserBody.model_validate({"email": "a@b.c"})
    assert _message(caught.value) == "password required"

    with pytest.raises(ValidationError) as caught:
        CreateUserBody.model_validate({"email": "a@b.c", "password": 1})
    assert _message(caught.value) == "password required"

    with pytest.raises(ValidationError) as caught:
        CreateUserBody.model_validate(
            {"email": "a@b.c", "password": "pw", "name": 1}
        )
    assert _message(caught.value) == "name must be a string"

    with pytest.raises(ValidationError) as caught:
        CreateUserBody.model_validate(
            {"email": "a@b.c", "password": "pw", "role": "nope"}
        )
    assert _message(caught.value) == "invalid role"


def test_demo_user_body_ignores_invalid_role_because_force_role_wins():
    body = DemoUserBody.model_validate(
        {"email": "a@b.c", "password": "pw", "role": "nope"}
    )
    assert body.email == "a@b.c"
