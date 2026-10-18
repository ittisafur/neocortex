"""Port of `dedupe.test.ts` (`scout-legacy/apps/api/src/services/`).

`candidate`/existing-row dicts use this repo's `""` (not `None`) convention
for "no value" fields; `find_duplicate_business_id` returns `""` (not
`None`) for the "no match" case, ported as an empty-string assertion
instead of `toBeNull()`.
"""

from __future__ import annotations

from neocortex.scout.dedupe import find_duplicate_business_id

BASE_EXISTING = [
    {
        "id": "biz_1",
        "google_place_id": "places/abc",
        "domain": "abcplumbing.com",
        "phone": "5125551212",
        "name": "ABC Plumbing LLC",
        "address": "100 Main St Austin TX",
    }
]


def _candidate(**overrides: object) -> dict:
    base = {
        "provider_record_id": "places/other",
        "name": "Other Business",
        "address": "",
        "phone": "",
        "website_url": "",
        "domain": "",
    }
    base.update(overrides)
    return base


def test_matches_provider_place_id():
    candidate = _candidate(provider_record_id="places/abc")
    assert find_duplicate_business_id(candidate, BASE_EXISTING) == "biz_1"


def test_matches_normalized_domain():
    candidate = _candidate(
        website_url="https://www.abcplumbing.com/contact",
        domain="www.abcplumbing.com",
    )
    assert find_duplicate_business_id(candidate, BASE_EXISTING) == "biz_1"


def test_matches_normalized_phone():
    candidate = _candidate(phone="+1 (512) 555-1212")
    assert find_duplicate_business_id(candidate, BASE_EXISTING) == "biz_1"


def test_matches_name_and_address():
    candidate = _candidate(name="ABC Plumbing", address="100 Main St, Austin, TX")
    assert find_duplicate_business_id(candidate, BASE_EXISTING) == "biz_1"


def test_returns_empty_string_when_no_match():
    candidate = _candidate(
        provider_record_id="places/zzz",
        name="Totally Different Co",
        address="9 Oak Ave",
        phone="9999999999",
        domain="different.com",
    )
    assert find_duplicate_business_id(candidate, BASE_EXISTING) == ""
