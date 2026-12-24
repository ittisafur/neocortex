"""Declarative models matching the migrated SQLite/D1 schema.

Schema is owned by `infra/migrations/*.sql`. Never call `create_all` in app code.
JSON payloads stay TEXT, matching the existing columns.
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Activity(Base):
    __tablename__ = 'activities'
    __table_args__ = (
        Index('idx_activities_workspace', 'workspace_id', 'created_at'),
        Index('idx_activities_deal', 'deal_id', 'created_at'),
        Index('idx_activities_business', 'business_id', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ws_default'"))
    business_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    deal_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    actor_user_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    meta_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Appointment(Base):
    __tablename__ = 'appointments'
    __table_args__ = (
        Index('idx_appointments_slot', 'date', 'time', 'status'),
        Index('idx_appointments_created', text('created_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[str] = mapped_column(Text, nullable=False)
    time: Mapped[str] = mapped_column(Text, nullable=False)
    service: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'booked'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class BusinessEnrichment(Base):
    __tablename__ = 'business_enrichment'
    __table_args__ = (
        UniqueConstraint('business_id'),
        Index('idx_business_enrichment_enriched_at', 'enriched_at'),
        Index('idx_business_enrichment_status', 'enrich_status'),
        Index('idx_business_enrichment_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    enrich_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    contacts_found: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    enriched_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class BusinessResearch(Base):
    __tablename__ = 'business_research'
    __table_args__ = (
        UniqueConstraint('business_id'),
        Index('idx_business_research_status', 'research_status'),
        Index('idx_business_research_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    website_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    website_title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    website_technology: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    ssl_enabled: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    mobile_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    performance_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    seo_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    conversion_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    lead_capture_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    technical_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    has_contact_form: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_booking: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_chat: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_online_payment: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_analytics: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_social_links: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_phone_cta: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_email_cta: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    has_google_profile: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    signals_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    pages_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    research_summary: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    research_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    researched_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class BusinessSource(Base):
    __tablename__ = 'business_sources'
    __table_args__ = (
        Index('business_sources_provider_record_uidx', 'provider', 'provider_record_id', unique=True),
        Index('idx_business_sources_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_record_id: Mapped[str] = mapped_column(Text, nullable=False)
    raw_reference: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    first_seen_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False)


class Business(Base):
    __tablename__ = 'businesses'
    __table_args__ = (
        Index('idx_businesses_name', 'name'),
        Index('idx_businesses_lifecycle_status', 'lifecycle_status'),
        Index('idx_businesses_phone', 'phone'),
        Index('idx_businesses_state', 'state'),
        Index('idx_businesses_country', 'country'),
        Index('idx_businesses_industry', 'industry'),
        Index('idx_businesses_google_place_id', 'google_place_id'),
        Index('idx_businesses_domain', 'domain'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    legal_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    domain: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    website_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    industry: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    country: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    city: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    postal_code: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    address: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    latitude: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    longitude: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    phone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    google_place_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    apollo_org_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    employee_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    business_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    google_maps_uri: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    rating: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    photo_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    gbp_claim_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    gbp_claim_checked_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    gbp_claim_raw_snippet: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'manual'"))
    lifecycle_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'discovered'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class CallLog(Base):
    __tablename__ = 'call_logs'
    __table_args__ = (
        Index('idx_call_logs_phone', 'phone_number'),
        Index('idx_call_logs_room', 'room'),
        Index('idx_call_logs_timestamp', text('timestamp DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    phone_number: Mapped[str] = mapped_column(Text, nullable=False)
    lead_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    outcome: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    timestamp: Mapped[str] = mapped_column(Text, nullable=False)
    transcript: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    room: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class CallTask(Base):
    __tablename__ = 'call_tasks'
    __table_args__ = (
        Index('idx_call_tasks_business', 'business_id'),
        Index('idx_call_tasks_phone_status', 'phone', 'status'),
        Index('idx_call_tasks_status', 'status', text('created_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    lead_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    company_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    company_profile_id: Mapped[str] = mapped_column(Text, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    call_opener: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    messaging_angle: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    pain_points_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    qualification_questions_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    scout_handoff_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    scout_callback_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    scout_callback_secret: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    room: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    outcome: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    error: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    consent_ref: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class CampaignLead(Base):
    __tablename__ = 'campaign_leads'
    __table_args__ = (
        Index('campaign_leads_campaign_business_uidx', 'campaign_id', 'business_id', unique=True),
        Index('idx_campaign_leads_status', 'status'),
        Index('idx_campaign_leads_business_id', 'business_id'),
        Index('idx_campaign_leads_campaign_id', 'campaign_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    campaign_id: Mapped[str] = mapped_column(Text, ForeignKey('campaigns.id', ondelete='CASCADE'), nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'discovered'"))
    added_at: Mapped[str] = mapped_column(Text, nullable=False)


class Campaign(Base):
    __tablename__ = 'campaigns'
    __table_args__ = (
        Index('idx_campaigns_created_by_created_at', 'created_by_user_id', 'created_at'),
        Index('idx_campaigns_icp_id', 'icp_id'),
        Index('idx_campaigns_atlas_icp_id', 'atlas_icp_id'),
        Index('idx_campaigns_status', 'status'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    industry: Mapped[str] = mapped_column(Text, nullable=False)
    geography_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    filters_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    atlas_icp_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    atlas_icp_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    atlas_profile_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    autopilot_enabled: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    autopilot_target_leads: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('40'))
    autopilot_min_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0.55'))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    icp_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_by_user_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class CompanyProfile(Base):
    __tablename__ = 'company_profiles'
    __table_args__ = (
        CheckConstraint("kind IN ('freelancer', 'agency')"),
        Index('idx_company_profiles_updated', text('updated_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    service_areas: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    pricing: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    hours: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    guarantees: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    benefits: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    booking_rules: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    prohibited_claims: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    sales_tone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    services_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    faqs_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    qualification_questions_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    objection_responses_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    escalation_phone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    escalation_email: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    website_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'freelancer'"))


class Contact(Base):
    __tablename__ = 'contacts'
    __table_args__ = (
        Index('ux_contacts_business_email', 'business_id', 'email', unique=True, sqlite_where=text("email <> ''")),
        Index('idx_contacts_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    first_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    last_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    email: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    email_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    phone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    linkedin_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    source_provider: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    is_primary: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    verified_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    enriched_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    manual_override: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    stale: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))


class Deal(Base):
    __tablename__ = 'deals'
    __table_args__ = (
        Index('idx_deals_owner', 'owner_user_id', 'stage'),
        Index('idx_deals_business', 'business_id', 'updated_at'),
        Index('idx_deals_workspace_stage', 'workspace_id', 'stage'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ws_default'"))
    business_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    stage: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'qualified'"))
    value_cents: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'USD'"))
    owner_user_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    proposal_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    invoice_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    closed_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ErrorLog(Base):
    __tablename__ = 'error_logs'
    __table_args__ = (
        Index('idx_error_logs_timestamp', text('timestamp DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'error'"))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    timestamp: Mapped[str] = mapped_column(Text, nullable=False)


class Icp(Base):
    __tablename__ = 'icps'
    __table_args__ = (
        Index('idx_icps_status', 'status', text('updated_at DESC')),
        Index('idx_icps_profile', 'profile_id', text('version DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    profile_id: Mapped[str] = mapped_column(Text, ForeignKey('company_profiles.id', ondelete='CASCADE'), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('1'))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    prompt: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    icp_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    approved_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class InboundText(Base):
    __tablename__ = 'inbound_texts'
    __table_args__ = (
        Index('idx_inbound_texts_from', 'from_number', text('received_at DESC')),
        Index('idx_inbound_texts_received', text('received_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    from_number: Mapped[str] = mapped_column(Text, nullable=False)
    to_number: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'zadarma'"))


class Job(Base):
    __tablename__ = 'jobs'
    __table_args__ = (
        Index('idx_jobs_workflow', 'workflow_instance_id'),
        Index('idx_jobs_status', 'status', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    entity_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_instance_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class KnowledgeChunk(Base):
    __tablename__ = 'knowledge_chunks'
    __table_args__ = (
        Index('idx_knowledge_chunks_document', 'document_id'),
        Index('idx_knowledge_chunks_profile', 'profile_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    document_id: Mapped[str] = mapped_column(Text, ForeignKey('knowledge_documents.id', ondelete='CASCADE'), nullable=False)
    profile_id: Mapped[str] = mapped_column(Text, ForeignKey('company_profiles.id', ondelete='CASCADE'), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class KnowledgeDocument(Base):
    __tablename__ = 'knowledge_documents'
    __table_args__ = (
        Index('idx_knowledge_documents_profile', 'profile_id', text('uploaded_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    profile_id: Mapped[str] = mapped_column(Text, ForeignKey('company_profiles.id', ondelete='CASCADE'), nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    r2_key: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'application/pdf'"))
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('1'))
    active: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('1'))
    error: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    uploaded_at: Mapped[str] = mapped_column(Text, nullable=False)
    processed_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class LatencyMetric(Base):
    __tablename__ = 'latency_metrics'
    __table_args__ = (
        Index('idx_latency_metrics_recorded', text('recorded_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    reply_gap_ms: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    speech_ms: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    recorded_at: Mapped[str] = mapped_column(Text, nullable=False)


class LeadBrief(Base):
    __tablename__ = 'lead_briefs'
    __table_args__ = (
        UniqueConstraint('business_id'),
        Index('idx_lead_briefs_business_id', 'business_id'),
        Index('idx_lead_briefs_verdict', 'verdict'),
        Index('idx_lead_briefs_verdict_score', 'verdict_score'),
        Index('idx_lead_briefs_service_keys', 'service_keys'),
        Index('idx_lead_briefs_status', 'status'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    verdict: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    verdict_score: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    headline: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    service_keys: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    analysis_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    qualification_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    services_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    angles_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    pitch_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    facts_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    models_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    input_hash: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    error: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    run_token: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class LeadDossier(Base):
    __tablename__ = 'lead_dossiers'
    __table_args__ = (
        Index('idx_lead_dossiers_campaign', 'campaign_id'),
        Index('idx_lead_dossiers_business', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    campaign_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    angle: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    call_opener: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    email_snippet: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    talk_track_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    gbp_gaps_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    pain_summary_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    opportunity_summary_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    contact_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    icp_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    icp_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    raw_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class LeadScore(Base):
    __tablename__ = 'lead_scores'
    __table_args__ = (
        UniqueConstraint('business_id'),
        Index('idx_lead_scores_overall', 'overall_score'),
        Index('idx_lead_scores_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    fit_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    need_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    timing_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    contactability_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    service_fit_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    explanation_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    model_version: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    scored_at: Mapped[str] = mapped_column(Text, nullable=False)


class Opportunity(Base):
    __tablename__ = 'opportunities'
    __table_args__ = (
        Index('idx_opportunities_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    service_category: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    estimated_value_low: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    estimated_value_high: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    confidence: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    evidence: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class OutreachHandoff(Base):
    __tablename__ = 'outreach_handoffs'
    __table_args__ = (
        Index('idx_outreach_handoffs_workspace', 'workspace_id', 'created_at'),
        Index('idx_outreach_handoffs_channel_status', 'channel', 'status'),
        Index('idx_outreach_handoffs_business', 'business_id', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ws_default'"))
    business_id: Mapped[str] = mapped_column(Text, nullable=False)
    campaign_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    dossier_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    external_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    result_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    error: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class PainPoint(Base):
    __tablename__ = 'pain_points'
    __table_args__ = (
        Index('idx_pain_points_business_id', 'business_id'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    business_id: Mapped[str] = mapped_column(Text, ForeignKey('businesses.id', ondelete='CASCADE'), nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    evidence: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    confidence: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ai'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class PromptTemplate(Base):
    __tablename__ = 'prompt_templates'

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Proposal(Base):
    __tablename__ = 'proposals'
    __table_args__ = (
        Index('idx_proposals_sign_token', 'sign_token', unique=True),
        Index('idx_proposals_deal', 'deal_id', 'status'),
        Index('idx_proposals_business', 'business_id', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ws_default'"))
    business_id: Mapped[str] = mapped_column(Text, nullable=False)
    deal_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    report_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    body_html: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    r2_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    sign_token: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    esign_provider: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'local'"))
    esign_external_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    signed_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    signer_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    signer_email: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ProviderUsage(Base):
    __tablename__ = 'provider_usage'
    __table_args__ = (
        Index('idx_provider_usage_day', 'provider', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    credits_used: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default=text('0'))
    meta_json: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'{}'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Recording(Base):
    __tablename__ = 'recordings'
    __table_args__ = (
        Index('idx_recordings_phone', 'phone', text('created_at DESC')),
        Index('idx_recordings_room', 'room', text('created_at DESC')),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    room: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    r2_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class RuntimeSetting(Base):
    __tablename__ = 'runtime_settings'

    key: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class SalesReport(Base):
    __tablename__ = 'sales_reports'
    __table_args__ = (
        Index('idx_sales_reports_business', 'business_id', 'created_at'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ws_default'"))
    business_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ready'"))
    r2_key: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    public_path: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    html_body: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    brand_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Session(Base):
    __tablename__ = 'sessions'
    __table_args__ = (
        UniqueConstraint('token'),
        Index('idx_sessions_user', 'user_id'),
        Index('idx_sessions_token', 'token'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Suppression(Base):
    __tablename__ = 'suppressions'
    __table_args__ = (
        UniqueConstraint('kind', 'value'),
        CheckConstraint("kind IN ('phone', 'email', 'domain')"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class User(Base):
    __tablename__ = 'users'
    __table_args__ = (
        UniqueConstraint('email'),
        Index('idx_users_email_lower', text('lower(email)'), unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))


class WorkspaceInvite(Base):
    __tablename__ = 'workspace_invites'
    __table_args__ = (
        UniqueConstraint('token'),
        Index('idx_invites_token', 'token'),
        Index('idx_invites_workspace', 'workspace_id', 'status'),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'seller'"))
    token: Mapped[str] = mapped_column(Text, nullable=False)
    invited_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class WorkspaceMembership(Base):
    __tablename__ = 'workspace_memberships'
    __table_args__ = (
        Index('idx_memberships_user', 'user_id'),
        Index('idx_memberships_workspace_user', 'workspace_id', 'user_id', unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(Text, ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ops'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Workspace(Base):
    __tablename__ = 'workspaces'
    __table_args__ = (
        Index('idx_workspaces_slug', 'slug', unique=True),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    slug: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    invoice_app_url: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    brand_name: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'Neocortex'"))
    brand_accent: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'#1463FF'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

