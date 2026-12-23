"""Business dedupe matching for Scout discovery.

Ported from `findDuplicateBusinessId` in
`scout-legacy/apps/api/src/services/dedupe.ts` — logic only, not syntax.
Checked in this exact priority order, same as the TS original: provider
place id, then normalized domain, then normalized phone, then a
normalized `name|address` key.

Deviation from the TS source: `DiscoveredBusiness`/`ExistingBusinessMatch`
there use `string | null` fields; here `candidate`/`existing` rows are
plain dicts with `""` (not `None`) for "no value", and the function
returns `""` (not `None`) when nothing matches, so callers can do
`if dup_id:` directly.
"""

from __future__ import annotations

from neocortex.scout.normalize import (
    is_shared_host,
    normalize_address_key,
    normalize_domain,
    normalize_phone,
)


def _is_shared_page(domain: str) -> bool:
    """Two businesses with Facebook pages share "facebook.com". A subdomain
    like acme.wixsite.com still belongs to one business."""
    root = domain.removeprefix("m.").removeprefix("business.")
    return is_shared_host(root) and root.count(".") == 1


def find_duplicate_business_id(candidate: dict, existing: list[dict]) -> str:
    """`candidate` keys: `provider_record_id`, `domain`, `website_url`,
    `phone`, `name`, `address` (all strings, `""` if absent).

    `existing` row keys: `id`, `google_place_id`, `domain`, `phone`,
    `name`, `address` (same convention).
    """
    provider_record_id = candidate.get("provider_record_id", "")
    for row in existing:
        if (
            provider_record_id
            and row.get("google_place_id")
            and provider_record_id == row["google_place_id"]
        ):
            return row["id"]

    candidate_domain = normalize_domain(
        candidate.get("domain") or candidate.get("website_url", "")
    )
    if candidate_domain and not _is_shared_page(candidate_domain):
        for row in existing:
            if row.get("domain") and row["domain"] == candidate_domain:
                return row["id"]

    candidate_phone = normalize_phone(candidate.get("phone", ""))
    if candidate_phone:
        for row in existing:
            if row.get("phone") and normalize_phone(row["phone"]) == candidate_phone:
                return row["id"]

    candidate_key = normalize_address_key(
        candidate.get("name", ""), candidate.get("address", "")
    )
    for row in existing:
        if normalize_address_key(row.get("name", ""), row.get("address", "")) == candidate_key:
            return row["id"]

    return ""
