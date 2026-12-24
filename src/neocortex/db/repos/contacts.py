"""Repo for the `contacts` table. See `infra/migrations/0004_scout_ai.sql`.

Ported from contact insert/list paths in
`scout-legacy/apps/api/src/services/enrichment.ts` and the primary-first
read in `dossier.ts`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, delete, func, select, update

from neocortex.db.models import Contact
from neocortex.db.session import Database, row_to_dict

# Leave headroom under D1's 100 bound-parameter cap.
_IN_CHUNK = 90


def _chunks(values: list[str], size: int = _IN_CHUNK) -> list[list[str]]:
    return [values[i : i + size] for i in range(0, len(values), size)]


class ContactsRepo:
    def __init__(self, db: Any) -> None:
        self._db = db if isinstance(db, Database) else Database(db)

    async def list_for_business(self, business_id: str) -> list[dict[str, Any]]:
        with self._db.session() as session:
            rows = session.scalars(
                select(Contact)
                .where(Contact.business_id == business_id)
                .order_by(
                    Contact.stale.asc(),
                    Contact.is_primary.desc(),
                    Contact.created_at.desc(),
                )
            ).all()
            return [row_to_dict(row) for row in rows]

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
        with self._db.session() as session:
            if email:
                row = session.scalars(
                    select(Contact).where(
                        Contact.business_id == business_id, Contact.email == email
                    )
                ).first()
                if row is not None or not linkedin_url:
                    return row_to_dict(row) if row is not None else None
                # Someone first saved by profile only, whose email is now known.
                row = session.scalars(
                    select(Contact).where(
                        Contact.business_id == business_id,
                        Contact.email == "",
                        Contact.linkedin_url == linkedin_url,
                    )
                ).first()
                return row_to_dict(row) if row is not None else None
            if linkedin_url:
                row = session.scalars(
                    select(Contact).where(
                        Contact.business_id == business_id,
                        Contact.linkedin_url == linkedin_url,
                    )
                ).first()
                if row is not None:
                    return row_to_dict(row)
            if phone:
                row = session.scalars(
                    select(Contact).where(
                        Contact.business_id == business_id,
                        Contact.email == "",
                        Contact.phone == phone,
                    )
                ).first()
                if row is not None:
                    return row_to_dict(row)
            if full_name:
                row = session.scalars(
                    select(Contact).where(
                        Contact.business_id == business_id,
                        Contact.email == "",
                        func.lower(Contact.full_name) == full_name.lower(),
                        func.lower(Contact.title) == title.lower(),
                    )
                ).first()
                return row_to_dict(row) if row is not None else None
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
        contact_id = existing["id"]
        if existing.get("manual_override"):
            with self._db.session() as session:
                session.execute(
                    update(Contact)
                    .where(Contact.id == contact_id)
                    .values(stale=0, updated_at=now)
                )
                row = session.scalars(
                    select(Contact).where(Contact.id == contact_id)
                ).first()
                assert row is not None
                return row_to_dict(row)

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

        with self._db.session() as session:
            session.execute(
                update(Contact)
                .where(Contact.id == contact_id)
                .values(
                    full_name=keep("full_name", full_name),
                    first_name=keep("first_name", first_name),
                    last_name=keep("last_name", last_name),
                    title=keep("title", title),
                    email=keep("email", email),
                    email_status=status,
                    phone=keep("phone", phone),
                    linkedin_url=keep("linkedin_url", linkedin_url),
                    source_provider=(
                        (source_provider or "")
                        if stronger and source_provider
                        else str(existing.get("source_provider") or "")
                    ),
                    confidence=(
                        float(confidence or 0)
                        if stronger
                        else float(existing.get("confidence") or 0)
                    ),
                    verified_at=verified,
                    enriched_at=enriched_at or now,
                    stale=0,
                    updated_at=now,
                )
            )
            row = session.scalars(
                select(Contact).where(Contact.id == contact_id)
            ).first()
            assert row is not None
            return row_to_dict(row)

    async def mark_stale_except(
        self, business_id: str, seen_ids: list[str], *, sources: list[str]
    ) -> None:
        """Flag contacts from `sources` that the latest run did not return
        (manual rows exempt)."""
        if not sources:
            return
        # SQLAlchemy binds stale/is_primary/manual_override as well as
        # business_id, sources and seen ids. Stay at D1's 100-parameter cap.
        n_params = 4 + len(sources) + len(seen_ids)
        with self._db.session() as session:
            if n_params <= 100:
                stmt = (
                    update(Contact)
                    .where(
                        Contact.business_id == business_id,
                        Contact.manual_override == 0,
                        Contact.source_provider.in_(sources),
                    )
                    .values(stale=1, is_primary=0)
                )
                if seen_ids:
                    stmt = stmt.where(Contact.id.notin_(seen_ids))
                session.execute(stmt)
                return

            candidate_ids: list[str] = []
            for source_chunk in _chunks(list(sources)):
                candidate_ids.extend(
                    session.scalars(
                        select(Contact.id).where(
                            Contact.business_id == business_id,
                            Contact.manual_override == 0,
                            Contact.source_provider.in_(source_chunk),
                        )
                    ).all()
                )
            seen = set(seen_ids)
            stale_ids = [cid for cid in candidate_ids if cid not in seen]
            for id_chunk in _chunks(stale_ids):
                session.execute(
                    update(Contact)
                    .where(
                        Contact.id.in_(id_chunk),
                        Contact.manual_override == 0,
                    )
                    .values(stale=1, is_primary=0)
                )

    async def set_primary(self, business_id: str, contact_id: str) -> None:
        with self._db.session() as session:
            session.execute(
                update(Contact)
                .where(Contact.business_id == business_id)
                .values(
                    is_primary=case((Contact.id == contact_id, 1), else_=0)
                )
            )

    async def delete_for_business(self, business_id: str) -> None:
        with self._db.session() as session:
            session.execute(delete(Contact).where(Contact.business_id == business_id))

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
        with self._db.session() as session:
            session.add(
                Contact(
                    id=row_id,
                    business_id=business_id,
                    full_name=full_name or "",
                    first_name=first_name or "",
                    last_name=last_name or "",
                    title=title or "",
                    email=email or "",
                    email_status=email_status or "unknown",
                    phone=phone or "",
                    linkedin_url=linkedin_url or "",
                    source_provider=source_provider or "",
                    confidence=float(confidence or 0),
                    is_primary=1 if is_primary else 0,
                    verified_at=verified_at or "",
                    enriched_at=enriched,
                    created_at=now,
                    updated_at=now,
                    manual_override=0,
                    stale=0,
                )
            )
            row = session.scalars(select(Contact).where(Contact.id == row_id)).first()
            assert row is not None
            return row_to_dict(row)
