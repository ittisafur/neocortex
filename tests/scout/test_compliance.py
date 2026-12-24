"""Pure-function tests for the outbound AI-call gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from scout_fakes import FakeD1, _new_sqlite_conn
from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.suppressions import SuppressionsRepo
from neocortex.scout.compliance import (
    can_ai_call,
    classify_market,
    decide_call,
    is_business_main_line,
    is_removal_request,
    national_to_e164,
)

_ROOT = Path(__file__).resolve().parents[2]
_VOICE = _ROOT / "infra" / "migrations" / "0005_voice.sql"
_COMPLIANCE = _ROOT / "infra" / "migrations" / "0016_call_compliance.sql"


def _compliance_db() -> FakeD1:
    conn = _new_sqlite_conn()
    conn.executescript(_VOICE.read_text())
    conn.executescript(_COMPLIANCE.read_text())
    conn.commit()
    return FakeD1(conn)


@pytest.mark.parametrize(
    "number,market",
    [
        ("+15125550100", "US"),
        ("+14165550100", "CA"),  # 416 Toronto
        ("+442079460958", "UK"),
        ("+4930123456", "EU"),
        ("+33142685300", "EU"),
        ("+8801712345678", "OTHER"),
    ],
)
def test_classify_market(number, market):
    assert classify_market(number) == market


@pytest.mark.parametrize(
    "raw,country,expected",
    [
        ("(512) 555-0100", "US", "+15125550100"),
        ("1-512-555-0100", "US", "+15125550100"),
        ("416 555 0100", "CA", "+14165550100"),
        ("020 7946 0958", "GB", "+442079460958"),
        ("+49 30 123456", "DE", "+4930123456"),
        ("0044 20 7946 0958", "", "+442079460958"),
        ("555-0100", "US", ""),  # too short to be a US number
        ("(512) 555-0100", "", ""),  # unknown country, no prefix
        ("", "US", ""),
    ],
)
def test_national_to_e164(raw, country, expected):
    assert national_to_e164(raw, country) == expected


def test_main_line_matches_national_digits_only():
    assert is_business_main_line("+15125550100", "(512) 555-0100", "US")
    assert is_business_main_line("+442079460958", "020 7946 0958", "GB")
    assert not is_business_main_line("+15125559999", "(512) 555-0100", "US")
    assert not is_business_main_line("+15125550100", "0100", "US")
    assert not is_business_main_line("+15125550100", "", "US")
    # Same digits in another country, or an unknown one, is not the main line.
    assert not is_business_main_line("+915125550100", "(512) 555-0100", "US")
    assert not is_business_main_line("+15125550100", "(512) 555-0100", "")


def test_decision_rules():
    main = "(512) 555-0100"
    # Main line passes with no consent.
    d = decide_call("+15125550100", business_phone=main, business_country="US")
    assert d.allowed and d.basis == "business_main_line" and d.market == "US"
    # Any other number needs consent.
    assert not decide_call("+15125551234", business_phone=main, business_country="US").allowed
    d = decide_call("+15125551234", business_phone=main, business_country="US", consent_ref="form 12/1")
    assert d.allowed and d.basis == "consent"
    # Suppression beats consent and main-line status.
    assert not decide_call(
        "+15125550100", business_phone=main, business_country="US", consent_ref="x", suppressed=True
    ).allowed
    # EU: even the main line needs consent.
    assert not decide_call("+4930123456", business_phone="030 123456").allowed
    assert decide_call("+4930123456", consent_ref="opt-in").allowed


@pytest.mark.parametrize(
    "outcome,reason,expected",
    [
        ("not_interested", "requested removal", True),
        ("callback", "Please don\u2019t call me again", True),
        ("booked", "wants junk removal service", False),
        ("not_interested", "too expensive", False),
    ],
)
def test_removal_requests_count_whatever_the_outcome(outcome, reason, expected):
    assert is_removal_request(outcome, reason) is expected


def test_trunk_zero_spelling_is_the_same_number():
    for raw in ("+44 (0)20 7946 0958", "+44 ( 0 ) 20 7946 0958", "0044 (0)20 7946 0958"):
        assert national_to_e164(raw) == "+442079460958"


@pytest.mark.asyncio
async def test_is_suppressed_matches_kind_and_value():
    db = _compliance_db()
    repo = SuppressionsRepo(db)
    await repo.add("email", "lead@example.com", reason="asked")
    assert await repo.is_suppressed("email", "lead@example.com")
    assert not await repo.is_suppressed("phone", "lead@example.com")
    assert not await repo.is_suppressed("domain", "lead@example.com")


@pytest.mark.asyncio
async def test_can_ai_call_reuses_latest_prior_task_consent():
    db = _compliance_db()
    businesses = BusinessesRepo(db)
    biz = await businesses.create(
        name="Acme", phone="(512) 555-0100", country="US"
    )
    other = "+15125551234"
    conn = db._conn
    conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_old', ?, 'prof', ?, 'old-consent', '2026-01-01T00:00:00+00:00',
                  '2026-01-01T00:00:00+00:00')
        """,
        (other, biz["id"]),
    )
    conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_new', ?, 'prof', ?, 'new-consent', '2026-06-01T00:00:00+00:00',
                  '2026-06-01T00:00:00+00:00')
        """,
        (other, biz["id"]),
    )
    conn.commit()

    decision = await can_ai_call(db, phone=other)
    assert decision.allowed
    assert decision.basis == "consent"


@pytest.mark.asyncio
async def test_can_ai_call_uses_prior_task_that_only_has_consent_ref():
    db = _compliance_db()
    other = "+15125551234"
    db._conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_consent', ?, 'prof', '', 'form-12', '2026-01-01T00:00:00+00:00',
                  '2026-01-01T00:00:00+00:00')
        """,
        (other,),
    )
    db._conn.commit()

    decision = await can_ai_call(db, phone=other)
    assert decision.allowed
    assert decision.basis == "consent"


@pytest.mark.asyncio
async def test_can_ai_call_skips_prior_task_with_empty_business_and_consent():
    db = _compliance_db()
    other = "+15125551234"
    db._conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_consent', ?, 'prof', '', 'form-12', '2026-01-01T00:00:00+00:00',
                  '2026-01-01T00:00:00+00:00')
        """,
        (other,),
    )
    db._conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_empty', ?, 'prof', '', '', '2026-06-01T00:00:00+00:00',
                  '2026-06-01T00:00:00+00:00')
        """,
        (other,),
    )
    db._conn.commit()

    decision = await can_ai_call(db, phone=other)
    assert decision.allowed
    assert decision.basis == "consent"


@pytest.mark.asyncio
async def test_can_ai_call_prefers_newer_prior_task_over_older_consent():
    db = _compliance_db()
    businesses = BusinessesRepo(db)
    biz = await businesses.create(
        name="Acme", phone="(512) 555-0100", country="US"
    )
    other = "+15125551234"
    db._conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_old', ?, 'prof', '', 'old-consent', '2026-01-01T00:00:00+00:00',
                  '2026-01-01T00:00:00+00:00')
        """,
        (other,),
    )
    db._conn.execute(
        """
        INSERT INTO call_tasks (
          id, phone, company_profile_id, business_id, consent_ref, created_at, updated_at
        ) VALUES ('task_new', ?, 'prof', ?, '', '2026-06-01T00:00:00+00:00',
                  '2026-06-01T00:00:00+00:00')
        """,
        (other, biz["id"]),
    )
    db._conn.commit()

    decision = await can_ai_call(db, phone=other)
    assert not decision.allowed
    assert decision.basis == ""
