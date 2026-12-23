"""Port of `enrichment.test.ts` — helpers, website local, hunter URL, myaddr map."""

from __future__ import annotations

import pytest

from neocortex.scout.enrichment.hunter import build_hunter_domain_search_url
from neocortex.scout.enrichment.myaddr import map_myaddr_response
from neocortex.scout.enrichment.types import (
    ProviderRotateError,
    dedupe_people,
    normalize_email,
)
from neocortex.scout.enrichment.website_local import WebsiteLocalProvider
from urllib.parse import parse_qs, urlparse


def test_normalizes_emails() -> None:
    assert normalize_email("  Foo@Bar.COM ") == "foo@bar.com"
    assert normalize_email("not-an-email") == ""


def test_dedupes_by_email_preferring_higher_confidence() -> None:
    people = dedupe_people(
        [
            {
                "email": "a@x.com",
                "source_provider": "hunter",
                "confidence": 0.4,
                "full_name": "A",
                "title": "",
            },
            {
                "email": "A@X.com",
                "source_provider": "apollo",
                "confidence": 0.9,
                "full_name": "A Better",
                "title": "",
            },
            {
                "full_name": "No Email",
                "title": "Owner",
                "source_provider": "website",
                "confidence": 0.3,
                "email": "",
            },
        ]
    )
    assert len([p for p in people if p.get("email")]) == 1
    assert next(p for p in people if p.get("email"))["full_name"] == "A Better"
    assert any(p.get("full_name") == "No Email" for p in people)


def test_provider_rotate_error_marks_rotate() -> None:
    err = ProviderRotateError("quota", 429)
    assert err.retriable is True
    assert err.status == 429


@pytest.mark.asyncio
async def test_website_local_extracts_mailto_and_phone() -> None:
    provider = WebsiteLocalProvider()
    people = await provider.find_people(
        {
            "domain": "example.com",
            "company_name": "Example",
            "titles": ["Owner"],
            "evidence": [
                "mailto CTA on /: mailto:hello@example.com",
                "phone CTA on /",
            ],
            "business_phone": "+15551212",
        }
    )
    assert any(p.get("email") == "hello@example.com" for p in people)
    assert any(p.get("phone") == "+15551212" for p in people)


def test_hunter_domain_search_params() -> None:
    url = build_hunter_domain_search_url(
        "key",
        {
            "domain": "acme.com",
            "company_name": "Acme Inc",
            "titles": ["Owner", "CEO"],
        },
    )
    qs = parse_qs(urlparse(url).query)
    assert qs["domain"] == ["acme.com"]
    assert qs["company"] == ["Acme Inc"]
    assert qs["decision_maker"] == ["true"]
    # Title filters cost 1 credit per email from 2027-01-12.
    assert "job_titles" not in qs
    assert qs["decision_maker"] == ["true"]
    assert qs["type"] == ["personal"]
    assert qs["api_key"] == ["key"]


def test_hunter_works_with_company_only() -> None:
    url = build_hunter_domain_search_url(
        "key",
        {
            "domain": "",
            "company_name": "Acme Inc",
            "titles": ["Founder"],
        },
    )
    qs = parse_qs(urlparse(url).query)
    assert "domain" not in qs
    assert qs["company"] == ["Acme Inc"]


def test_myaddr_status_mapping() -> None:
    assert map_myaddr_response("ok") == "valid"
    assert map_myaddr_response("ok|email_exists") == "valid"
    assert map_myaddr_response("fail|email_disabled") == "invalid"
    assert map_myaddr_response("unknown|timeout") == "unknown"
    assert map_myaddr_response("fail|catch_all") == "catch_all"
    assert map_myaddr_response("unknown|catch_all") == "catch_all"


def test_myaddr_throws_on_disallowed() -> None:
    with pytest.raises(ProviderRotateError):
        map_myaddr_response("disallowed")
    with pytest.raises(ProviderRotateError):
        map_myaddr_response("need_email")


@pytest.mark.asyncio
async def test_website_local_uses_contact_hits() -> None:
    provider = WebsiteLocalProvider()
    people = await provider.find_people(
        {
            "domain": "abc.com",
            "company_name": "ABC",
            "titles": [],
            "contact_hits": [
                {"kind": "email", "value": "Owner@ABC.com", "source_path": "/"},
                {"kind": "phone", "value": "+15125550100", "source_path": "/"},
            ],
        }
    )
    assert [p["email"] for p in people] == ["owner@abc.com"]
