"""Unit tests for `neocortex.auth.roles` (stdlib-only)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from neocortex.auth.roles import (
    ALL_ROLES,
    DEMO_CAMPAIGN_DAILY_LIMIT,
    DEMO_TTL_DAYS,
    ROLE_ADMIN,
    ROLE_DEMO,
    ROLE_OPERATOR,
    ROLE_SUPERADMIN,
    SUPERADMIN_EMAIL,
    demo_expires_at_iso,
    is_adminish,
    is_demo,
    is_demo_expired,
    is_reserved_superadmin_email,
    is_superadmin,
    normalize_email,
)


def test_all_roles_frozenset():
    assert ALL_ROLES == frozenset(
        {ROLE_OPERATOR, ROLE_ADMIN, ROLE_SUPERADMIN, ROLE_DEMO}
    )
    assert DEMO_CAMPAIGN_DAILY_LIMIT == 5
    assert DEMO_TTL_DAYS == 90


def test_is_demo_and_adminish():
    assert is_demo(ROLE_DEMO) is True
    assert is_demo(ROLE_OPERATOR) is False
    assert is_adminish(ROLE_ADMIN) is True
    assert is_adminish(ROLE_SUPERADMIN) is True
    assert is_adminish(ROLE_OPERATOR) is False
    assert is_adminish(ROLE_DEMO) is False


def test_is_superadmin_is_role_only():
    assert is_superadmin(ROLE_SUPERADMIN) is True
    assert is_superadmin(ROLE_ADMIN) is False
    assert is_superadmin(ROLE_OPERATOR) is False
    assert is_superadmin(None) is False


def test_normalize_email():
    assert normalize_email("  Foo@Example.COM ") == "foo@example.com"
    assert normalize_email(None) == ""


def test_reserved_superadmin_email_any_case():
    assert is_reserved_superadmin_email(SUPERADMIN_EMAIL) is True
    assert is_reserved_superadmin_email(f"  {SUPERADMIN_EMAIL.upper()} ") is True
    assert is_reserved_superadmin_email("other@x.com") is False


def test_demo_expires_at_iso_adds_90_days():
    created = "2026-01-01T00:00:00+00:00"
    expiry = demo_expires_at_iso(created)
    parsed = datetime.fromisoformat(expiry)
    assert parsed == datetime(2026, 4, 1, tzinfo=timezone.utc)


def test_is_demo_expired_uses_expires_at():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    user = {
        "role": ROLE_DEMO,
        "expires_at": "2026-05-01T00:00:00+00:00",
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    assert is_demo_expired(user, now=now) is True
    assert is_demo_expired(user, now=datetime(2026, 4, 1, tzinfo=timezone.utc)) is False


def test_is_demo_expired_falls_back_to_created_at_plus_ttl():
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    user = {
        "role": ROLE_DEMO,
        "expires_at": "",
        "created_at": created.isoformat(),
    }
    before = created + timedelta(days=89)
    after = created + timedelta(days=91)
    assert is_demo_expired(user, now=before) is False
    assert is_demo_expired(user, now=after) is True


def test_is_demo_expired_false_for_non_demo():
    user = {
        "role": ROLE_OPERATOR,
        "expires_at": "2000-01-01T00:00:00+00:00",
        "created_at": "2000-01-01T00:00:00+00:00",
    }
    assert is_demo_expired(user) is False
