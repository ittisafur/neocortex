"""Scout → Voice handoff: insert a `call_tasks` row directly (no HTTP to
sales-agent, no `OUTREACH_WEBHOOK_SECRET` callback).

Replaces the lead-gen `HandoffService.queueVoice` path that POSTed to
`SALES_AGENT_URL/api/call-tasks` with callback URL/secret. Here Scout and
Voice share the same D1, so handoff is `CallTasksRepo.create` with
`business_id` set and `scout_callback_url` / `scout_callback_secret` left
empty.
"""

from __future__ import annotations

from typing import Any

from neocortex.db.repos.businesses import BusinessesRepo
from neocortex.db.repos.call_tasks import CallTasksRepo
from neocortex.db.repos.contacts import ContactsRepo
from neocortex.db.repos.lead_dossiers import LeadDossiersRepo
from neocortex.db.repos.profiles import ProfilesRepo
from neocortex.db.session import Database
from neocortex.scout.compliance import can_ai_call, national_to_e164
from neocortex.scout.schemas import DossierContact, DossierSnapshot


def _contact_phones(
    contacts: list[dict[str, Any]], dossier: dict[str, Any] | None
) -> list[str]:
    """Every phone we hold for the lead's contacts, primary-first."""
    phones = [str(row.get("phone") or "").strip() for row in contacts]
    if dossier:
        contact = dossier.get("contact") or {}
        if isinstance(contact, dict):
            parsed = DossierContact.model_validate(contact)
            phones.append(str(parsed.phone or "").strip())
    return [p for p in phones if p]


def _contact_name(contacts: list[dict[str, Any]], dossier: dict[str, Any] | None) -> str:
    for row in contacts:
        name = str(row.get("full_name") or "").strip()
        if name:
            return name
        first = str(row.get("first_name") or "").strip()
        last = str(row.get("last_name") or "").strip()
        combined = f"{first} {last}".strip()
        if combined:
            return combined
    if dossier:
        contact = dossier.get("contact") or {}
        if isinstance(contact, dict):
            parsed = DossierContact.model_validate(contact)
            name = str(parsed.fullName or parsed.full_name or "").strip()
            if name:
                return name
    return ""


def _dossier_questions(dossier: dict[str, Any] | None) -> list:
    if not dossier:
        return []
    snapshot = dossier.get("icp_snapshot") or {}
    if not isinstance(snapshot, dict):
        return []
    parsed = DossierSnapshot.model_validate(snapshot)
    raw = parsed.qualification_questions
    if isinstance(raw, list):
        return [str(q) for q in raw]
    return []


async def handoff_to_voice(
    env: Any,
    *,
    business_id: str,
    dossier_id: str = "",
    campaign_id: str = "",
    company_profile_id: str = "",
    phone: str = "",
    lead_name: str = "",
    company_name: str = "",
    call_opener: str = "",
    messaging_angle: str = "",
    pain_points: list | None = None,
    qualification_questions: list | None = None,
    consent_ref: str = "",
    staff_call: bool = False,
) -> dict[str, Any]:
    """Create a queued voice `call_task` for `business_id`.

    Picks the first candidate phone (explicit `phone`, `business.phone`, then
    contact/dossier phones) that passes `scout.compliance.can_ai_call`; raises
    `ValueError` when none does. Fills opener/angle/pains from
    LeadDossiersRepo when those kwargs are empty. Leaves
    `scout_callback_url` and `scout_callback_secret` empty (no webhook).

    `dossier_id` / `campaign_id` are accepted for API compatibility; dossier
    lookup is always by `business_id`. Returns `{"ok": True, "call_task": ...}`.
    Raises `ValueError` when the business is missing, phone cannot be
    resolved, or no company profile id is available.
    """
    # dossier_id / campaign_id accepted for API compatibility; not stored on call_tasks.
    _ = (dossier_id, campaign_id)

    db = Database(env.DB)
    business = await BusinessesRepo(db).get(business_id)
    if business is None:
        raise ValueError("Business not found")

    dossier = await LeadDossiersRepo(db).get_by_business_id(business_id)
    contacts = await ContactsRepo(db).list_for_business(business_id)

    profile_id = str(company_profile_id or "").strip() or str(
        getattr(env, "SALES_AGENT_COMPANY_PROFILE_ID", "") or ""
    ).strip()
    if not profile_id:
        # Desk handoff often omits the id; use the oldest knowledge profile.
        profiles = await ProfilesRepo(db).list()
        if profiles:
            profile_id = str(profiles[0].get("id") or "").strip()
    if not profile_id:
        raise ValueError(
            "company_profile_id required — create a knowledge profile or set "
            "SALES_AGENT_COMPANY_PROFILE_ID"
        )

    # Candidates in order: operator-supplied, the business's listed main line,
    # then enriched contact phones. The compliance gate decides which (if any)
    # may be dialled by the AI - enriched contact phones normally cannot,
    # because their line type (landline vs personal mobile) is unknown.
    country = str(business.get("country") or "")
    candidates: list[str] = []
    for raw in (
        str(phone or "").strip(),
        str(business.get("phone") or "").strip(),
        *_contact_phones(contacts, dossier),
    ):
        e164 = national_to_e164(raw, country) if raw else ""
        if e164 and e164 not in candidates:
            candidates.append(e164)
    if not candidates:
        raise ValueError("No phone number for voice handoff")
    # Consent, or a staff member's choice, covers one number: the one supplied,
    # else the lead's first. It must never carry over to another number picked
    # as a fallback.
    supplied = str(phone or "").strip()
    consented = national_to_e164(supplied, country) if supplied else candidates[0]

    resolved_phone = ""
    blocked_reasons: list[str] = []
    for candidate in candidates:
        decision = await can_ai_call(
            db,
            phone=candidate,
            business_id=business_id,
            consent_ref=consent_ref if candidate == consented else "",
            staff_call=staff_call and candidate == consented,
        )
        if decision.allowed:
            resolved_phone = candidate
            if candidate != consented:
                consent_ref = ""
            break
        blocked_reasons.append(f"{candidate}: {decision.reason}")
    if not resolved_phone:
        raise ValueError(
            "Call blocked by compliance gate - no callable number ("
            + "; ".join(blocked_reasons)
            + "). Use email or a manual follow-up, or record consent_ref."
        )

    resolved_lead = str(lead_name or "").strip() or _contact_name(contacts, dossier)
    if not resolved_lead:
        resolved_lead = str(business.get("name") or "")

    resolved_company = str(company_name or "").strip() or str(business.get("name") or "")

    opener = str(call_opener or "").strip()
    angle = str(messaging_angle or "").strip()
    pains = list(pain_points) if pain_points is not None else None
    questions = (
        list(qualification_questions) if qualification_questions is not None else None
    )

    if dossier:
        if not opener:
            opener = str(dossier.get("call_opener") or "")
        if not angle:
            angle = str(dossier.get("angle") or "")
        if pains is None:
            pains = list(dossier.get("pain_summary") or [])
        if questions is None:
            questions = _dossier_questions(dossier)

    if pains is None:
        pains = []
    if questions is None:
        questions = []

    call_task = await CallTasksRepo(db).create(
        phone=resolved_phone,
        company_profile_id=profile_id,
        lead_name=resolved_lead,
        company_name=resolved_company,
        business_id=business_id,
        call_opener=opener,
        messaging_angle=angle,
        pain_points=pains,
        qualification_questions=questions,
        scout_handoff_id="",
        scout_callback_url="",
        scout_callback_secret="",
        consent_ref=str(consent_ref or "").strip(),
    )
    return {"ok": True, "call_task": call_task}
