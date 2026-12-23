"""Repo for the `contacts` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from contact insert/list paths in
`scout-legacy/apps/api/src/services/enrichment.ts` and the primary-first
read in `dossier.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from neocortex.db.d1 import D1


class ContactsRepo:
    def __init__(self, db: D1) -> None:
        self._db = db

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        return await self._db.all(
            """
            SELECT * FROM contacts
            WHERE business_id = ?
            ORDER BY stale ASC, is_primary DESC, created_at DESC
            """,
            business_id,
        )

    async def find_match(
        self,
        business_id: str,
        *,
        email: str = "",
        linkedin_url: str = "",
        phone: str = "",
        full_name: str = "",
        title: str = "",
    ) -> dict[str, Any] | None:
        """Existing contact for the same person: email, then LinkedIn URL,
        then phone, then (name + title). Email is already lower-cased."""
        if email:
            row = await self._db.first(
                "SELECT * FROM contacts WHERE business_id = ? AND email = ?",
                business_id,
                email,
            )
            if row or not linkedin_url:
                return row
            # Someone first saved by profile only, whose email is now known.
            return await self._db.first(
                "SELECT * FROM contacts WHERE business_id = ? AND email = '' "
                "AND linkedin_url = ?",
                business_id,
                linkedin_url,
            )
        if linkedin_url:
            row = await self._db.first(
                "SELECT * FROM contacts WHERE business_id = ? AND linkedin_url = ?",
                business_id,
                linkedin_url,
            )
            if row:
                return row
        if phone:
            row = await self._db.first(
                "SELECT * FROM contacts WHERE business_id = ? AND email = '' "
                "AND phone = ?",
                business_id,
                phone,
            )
            if row:
                return row
        if full_name:
            return await self._db.first(
                "SELECT * FROM contacts WHERE business_id = ? AND email = '' "
                "AND lower(full_name) = ? AND lower(title) = ?",
                business_id,
                full_name.lower(),
                title.lower(),
            )
        return None

    async def merge_enriched(
        self,
        existing: dict[str, Any],
        *,
        full_name: str = "",
        first_name: str = "",
        last_name: str = "",
        title: str = "",
        email: str = "",
        email_status: str = "unknown",
        phone: str = "",
        linkedin_url: str = "",
        source_provider: str = "",
        confidence: float = 0,
        verified_at: str = "",
        enriched_at: str = "",
    ) -> dict[str, Any]:
        """Fold a fresh enrichment result into an existing contact.

        Blank fields are filled; a result with confidence >= the stored one
        also replaces source/status/confidence. A definite email status
        (valid/invalid/catch_all) is never downgraded to `unknown*` for the
        same address. Rows with `manual_override` are only marked as seen.
        """
        now = datetime.now(timezone.utc).isoformat()
        if existing.get("manual_override"):
            await self._db.run(
                "UPDATE contacts SET stale = 0, updated_at = ? WHERE id = ?",
                now,
                existing["id"],
            )
            row = await self._db.first(
                "SELECT * FROM contacts WHERE id = ?", existing["id"]
            )
            assert row is not None
            return row

        def keep(old_key: str, new: str) -> str:
            return str(existing.get(old_key) or "") or (new or "")

        stronger = float(confidence or 0) >= float(existing.get("confidence") or 0)
        old_status = str(existing.get("email_status") or "unknown")
        new_status = email_status or "unknown"
        same_email = (existing.get("email") or "") == (email or existing.get("email") or "")
        vague = ("unknown", "unknown_provider")
        if same_email and old_status in vague and new_status not in vague:
            # A real verification counts whoever re-found the address.
            status, verified = new_status, verified_at
        elif same_email and old_status not in vague and new_status in vague:
            status, verified = old_status, str(existing.get("verified_at") or "")
        elif stronger:
            status, verified = new_status, verified_at or str(existing.get("verified_at") or "")
        else:
            status, verified = old_status, str(existing.get("verified_at") or "")

        await self._db.run(
            """
            UPDATE contacts SET
                full_name = ?, first_name = ?, last_name = ?, title = ?,
                email = ?, email_status = ?, phone = ?, linkedin_url = ?,
                source_provider = ?, confidence = ?, verified_at = ?,
                enriched_at = ?, stale = 0, updated_at = ?
            WHERE id = ?
            """,
            keep("full_name", full_name),
            keep("first_name", first_name),
            keep("last_name", last_name),
            keep("title", title),
            keep("email", email),
            status,
            keep("phone", phone),
            keep("linkedin_url", linkedin_url),
            (source_provider or "") if stronger and source_provider else str(existing.get("source_provider") or ""),
            float(confidence or 0) if stronger else float(existing.get("confidence") or 0),
            verified,
            enriched_at or now,
            now,
            existing["id"],
        )
        row = await self._db.first("SELECT * FROM contacts WHERE id = ?", existing["id"])
        assert row is not None
        return row

    async def mark_stale_except(
        self, business_id: str, seen_ids: list[str], *, sources: list[str]
    ) -> None:
        """Flag contacts from `sources` that the latest run did not return
        (manual rows exempt)."""
        if not sources:
            return
        sql = "UPDATE contacts SET stale = 1, is_primary = 0 WHERE business_id = ? AND manual_override = 0"
        params: list[Any] = [business_id]
        sql += f" AND source_provider IN ({','.join('?' for _ in sources)})"
        params.extend(sources)
        if seen_ids:
            sql += f" AND id NOT IN ({','.join('?' for _ in seen_ids)})"
            params.extend(seen_ids)
        await self._db.run(sql, *params)

    async def set_primary(self, business_id: str, contact_id: str) -> None:
        await self._db.run(
            "UPDATE contacts SET is_primary = CASE WHEN id = ? THEN 1 ELSE 0 END "
            "WHERE business_id = ?",
            contact_id,
            business_id,
        )

    async def delete_for_business(self, business_id: str) -> None:
        await self._db.run("DELETE FROM contacts WHERE business_id = ?", business_id)

    async def insert(
        self,
        business_id: str,
        *,
        full_name: str = "",
        first_name: str = "",
        last_name: str = "",
        title: str = "",
        email: str = "",
        email_status: str = "unknown",
        phone: str = "",
        linkedin_url: str = "",
        source_provider: str = "",
        confidence: float = 0,
        is_primary: bool = False,
        verified_at: str = "",
        enriched_at: str = "",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        row_id = "ct_" + uuid.uuid4().hex
        enriched = enriched_at or now
        await self._db.run(
            """
            INSERT INTO contacts (
                id, business_id, full_name, first_name, last_name, title,
                email, email_status, phone, linkedin_url, source_provider,
                confidence, is_primary, verified_at, enriched_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row_id,
            business_id,
            full_name or "",
            first_name or "",
            last_name or "",
            title or "",
            email or "",
            email_status or "unknown",
            phone or "",
            linkedin_url or "",
            source_provider or "",
            float(confidence or 0),
            1 if is_primary else 0,
            verified_at or "",
            enriched,
            now,
            now,
        )
        row = await self._db.first("SELECT * FROM contacts WHERE id = ?", row_id)
        assert row is not None
        return row
