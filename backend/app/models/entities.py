"""SQLAlchemy models.

Conventions:
* Every tenant-scoped table has a non-null ``organization_id`` FK + index (RLS on PostgreSQL).
* Regulatory reference data (authorities, regulations, versions, clauses, obligations library,
  chunks) is global — it describes public regulations, not tenant data.
* ``data_origin`` marks provenance on records that could be confused with real data:
  ``official_source`` | ``user_upload`` | ``synthetic_demo`` | ``hypothetical_simulation``.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, JSONType


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Identity, organisations, RBAC
# ---------------------------------------------------------------------------
class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    entity_type: Mapped[str] = mapped_column(String(80), default="bank")
    jurisdictions: Mapped[list] = mapped_column(JSONType, default=list)
    business_units: Mapped[list] = mapped_column(JSONType, default=list)
    settings: Mapped[dict] = mapped_column(JSONType, default=dict)  # risk config, severity overrides
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    permissions: Mapped[list["Permission"]] = relationship(secondary="role_permissions", lazy="selectin")


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission_id: Mapped[int] = mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(120), default="")
    hashed_password: Mapped[str] = mapped_column(String(200))
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    role: Mapped[Role] = relationship(lazy="selectin")
    organization: Mapped[Organization] = relationship(lazy="selectin")


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Regulatory reference data (global)
# ---------------------------------------------------------------------------
class RegulatoryAuthority(Base):
    __tablename__ = "regulatory_authorities"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    jurisdiction: Mapped[str] = mapped_column(String(4), index=True)
    website: Mapped[str] = mapped_column(String(300))
    ingestion_method: Mapped[str] = mapped_column(String(40))  # official_api | rss_feed | manual_upload
    access_notes: Mapped[str] = mapped_column(Text, default="")


class RegulatorySource(TimestampMixin, Base):
    """A configured ingestion source (feed/API) with its sync state."""
    __tablename__ = "regulatory_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    authority_id: Mapped[int] = mapped_column(ForeignKey("regulatory_authorities.id"))
    name: Mapped[str] = mapped_column(String(200))
    ingestion_method: Mapped[str] = mapped_column(String(40))
    endpoint: Mapped[str] = mapped_column(String(400), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    automated: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=360)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str] = mapped_column(String(30), default="never_run")
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    access_notes: Mapped[str] = mapped_column(Text, default="")
    authority: Mapped[RegulatoryAuthority] = relationship(lazy="selectin")


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("regulatory_sources.id"), index=True)
    job_type: Mapped[str] = mapped_column(String(40))  # feed_sync | corpus_load | manual_upload | amendment_check
    trigger: Mapped[str] = mapped_column(String(30), default="manual")  # manual | scheduler | n8n | seed
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | success | partial | failed
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONType, default=dict)
    source: Mapped[RegulatorySource | None] = relationship(lazy="selectin")


class Regulation(TimestampMixin, Base):
    __tablename__ = "regulations"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    authority_id: Mapped[int] = mapped_column(ForeignKey("regulatory_authorities.id"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    citation: Mapped[str] = mapped_column(String(200), index=True)
    jurisdiction: Mapped[str] = mapped_column(String(4), index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    category_source: Mapped[str] = mapped_column(String(30), default="curator")
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    document_url: Mapped[str] = mapped_column(String(600))
    publication_date: Mapped[date | None] = mapped_column(Date)
    effective_date: Mapped[date | None] = mapped_column(Date)
    last_updated_date: Mapped[date | None] = mapped_column(Date)
    date_semantics: Mapped[str] = mapped_column(Text, default="")
    verification_status: Mapped[str] = mapped_column(String(40), default="unverified")
    document_status: Mapped[str] = mapped_column(String(30), default="in_force")
    applicable_entities: Mapped[list] = mapped_column(JSONType, default=list)
    ingestion_method: Mapped[str] = mapped_column(String(40))
    source_system: Mapped[str] = mapped_column(String(120), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    entities: Mapped[dict] = mapped_column(JSONType, default=dict)
    warnings: Mapped[list] = mapped_column(JSONType, default=list)
    current_version_id: Mapped[int | None] = mapped_column(Integer)
    authority: Mapped[RegulatoryAuthority] = relationship(lazy="selectin")


class RegulationVersion(Base):
    __tablename__ = "regulation_versions"
    __table_args__ = (UniqueConstraint("regulation_id", "version_date", name="uq_reg_version_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    regulation_id: Mapped[int] = mapped_column(ForeignKey("regulations.id", ondelete="CASCADE"), index=True)
    version_label: Mapped[str] = mapped_column(String(120))
    version_date: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    source_url: Mapped[str] = mapped_column(String(600))
    api_url: Mapped[str | None] = mapped_column(String(600))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    checksum: Mapped[str] = mapped_column(String(64))
    source_note: Mapped[str] = mapped_column(Text, default="")
    clause_count: Mapped[int] = mapped_column(Integer, default=0)
    change_summary: Mapped[dict | None] = mapped_column(JSONType)  # vs previous version
    severity: Mapped[str | None] = mapped_column(String(20))
    processing_status: Mapped[str] = mapped_column(String(20), default="processed")


class RegulatoryDocument(TimestampMixin, Base):
    """A regulatory update discovered from a feed/API or uploaded manually (the update feed)."""
    __tablename__ = "regulatory_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(200), unique=True)
    authority_id: Mapped[int] = mapped_column(ForeignKey("regulatory_authorities.id"), index=True)
    regulation_id: Mapped[int | None] = mapped_column(ForeignKey("regulations.id"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("regulatory_sources.id"))
    title: Mapped[str] = mapped_column(String(1000))
    url: Mapped[str] = mapped_column(String(800))
    doc_type: Mapped[str] = mapped_column(String(60))
    jurisdiction: Mapped[str] = mapped_column(String(4), index=True)
    publication_date: Mapped[date | None] = mapped_column(Date, index=True)
    effective_date: Mapped[date | None] = mapped_column(Date)
    abstract: Mapped[str] = mapped_column(Text, default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checksum: Mapped[str] = mapped_column(String(64), default="")
    ingestion_method: Mapped[str] = mapped_column(String(40))
    processing_status: Mapped[str] = mapped_column(String(20), default="processed")
    verification_status: Mapped[str] = mapped_column(String(40), default="verified_official_source")
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    entities: Mapped[dict] = mapped_column(JSONType, default=dict)
    severity: Mapped[str] = mapped_column(String(20), default="Informational", index=True)
    severity_score: Mapped[float] = mapped_column(Float, default=0)
    severity_factors: Mapped[list] = mapped_column(JSONType, default=list)
    raw_metadata: Mapped[dict] = mapped_column(JSONType, default=dict)
    data_origin: Mapped[str] = mapped_column(String(40), default="official_source")
    authority: Mapped[RegulatoryAuthority] = relationship(lazy="selectin")


class RegulatoryClause(Base):
    __tablename__ = "regulatory_clauses"
    __table_args__ = (Index("ix_clause_version_order", "version_id", "order_index"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    regulation_id: Mapped[int] = mapped_column(ForeignKey("regulations.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("regulation_versions.id", ondelete="CASCADE"), index=True)
    clause_ref: Mapped[str] = mapped_column(String(120))
    heading: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text)
    order_index: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer, default=0)
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    entities: Mapped[dict] = mapped_column(JSONType, default=dict)


class RegulatoryObligation(Base):
    """Obligation library entry extracted from a current-version clause (global)."""
    __tablename__ = "regulatory_obligations"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True)
    regulation_id: Mapped[int] = mapped_column(ForeignKey("regulations.id", ondelete="CASCADE"), index=True)
    clause_id: Mapped[int | None] = mapped_column(ForeignKey("regulatory_clauses.id", ondelete="SET NULL"))
    clause_ref: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(300), default="")
    modality: Mapped[str] = mapped_column(String(20), default="mandatory")
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    elements: Mapped[list] = mapped_column(JSONType, default=list)
    frequency: Mapped[str | None] = mapped_column(String(40))
    deadlines: Mapped[list] = mapped_column(JSONType, default=list)
    thresholds: Mapped[list] = mapped_column(JSONType, default=list)
    extraction_method: Mapped[str] = mapped_column(String(40), default="rule_based_v1")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    assessable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    regulation: Mapped[Regulation] = relationship(lazy="selectin")


class DocumentChunk(Base):
    """Retrieval unit (one per clause of the current version) with its embedding."""
    __tablename__ = "document_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    regulation_id: Mapped[int] = mapped_column(ForeignKey("regulations.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("regulation_versions.id", ondelete="CASCADE"), index=True)
    clause_id: Mapped[int | None] = mapped_column(ForeignKey("regulatory_clauses.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None] = mapped_column(String(120))


# ---------------------------------------------------------------------------
# Organisation compliance data (tenant-scoped)
# ---------------------------------------------------------------------------
class OrganizationPolicy(TimestampMixin, Base):
    __tablename__ = "organization_policies"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    policy_type: Mapped[str] = mapped_column(String(60))
    business_unit: Mapped[str] = mapped_column(String(120), default="")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="active")
    version: Mapped[str] = mapped_column(String(30), default="1.0")
    data_origin: Mapped[str] = mapped_column(String(40), default="user_upload")


class PolicyDocument(TimestampMixin, Base):
    __tablename__ = "policy_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("organization_policies.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    mime_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(600))
    extraction_method: Mapped[str] = mapped_column(String(40))
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    page_count: Mapped[int | None] = mapped_column(Integer)
    processing_status: Mapped[str] = mapped_column(String(30), default="processed")
    warnings: Mapped[list] = mapped_column(JSONType, default=list)
    injection_flags: Mapped[list] = mapped_column(JSONType, default=list)
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    data_origin: Mapped[str] = mapped_column(String(40), default="user_upload")
    policy: Mapped[OrganizationPolicy] = relationship(lazy="selectin")


class PolicySection(Base):
    __tablename__ = "policy_sections"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("policy_documents.id", ondelete="CASCADE"), index=True)
    section_ref: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    order_index: Mapped[int] = mapped_column(Integer)
    topics: Mapped[list] = mapped_column(JSONType, default=list)


class InternalControl(TimestampMixin, Base):
    __tablename__ = "internal_controls"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    policy_document_id: Mapped[int | None] = mapped_column(ForeignKey("policy_documents.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("policy_sections.id", ondelete="CASCADE"))
    description: Mapped[str] = mapped_column(Text)
    control_type: Mapped[str] = mapped_column(String(30))
    owner: Mapped[str | None] = mapped_column(String(160))
    frequency: Mapped[str | None] = mapped_column(String(40))
    topics: Mapped[list] = mapped_column(JSONType, default=list)
    extraction_method: Mapped[str] = mapped_column(String(40), default="rule_based_v1")
    effectiveness: Mapped[str] = mapped_column(String(30), default="not_tested")


class OrganizationObligation(TimestampMixin, Base):
    """Obligation register entry: an applicable obligation assigned within an organisation."""
    __tablename__ = "organization_obligations"
    __table_args__ = (UniqueConstraint("organization_id", "obligation_id", name="uq_org_obligation"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    obligation_id: Mapped[int] = mapped_column(ForeignKey("regulatory_obligations.id", ondelete="CASCADE"), index=True)
    business_unit: Mapped[str] = mapped_column(String(120), default="")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    frequency: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(60), default="Not Assessed")
    evidence_status: Mapped[str] = mapped_column(String(30), default="missing")
    last_reviewed_at: Mapped[date | None] = mapped_column(Date)
    next_review_at: Mapped[date | None] = mapped_column(Date, index=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")
    obligation: Mapped[RegulatoryObligation] = relationship(lazy="selectin")
    owner: Mapped[User | None] = relationship(lazy="selectin")


class ComplianceAssessment(TimestampMixin, Base):
    __tablename__ = "compliance_assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    jurisdiction: Mapped[str | None] = mapped_column(String(4))
    regulation_ids: Mapped[list] = mapped_column(JSONType, default=list)
    policy_document_ids: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(30), default="queued")  # queued | running | completed | failed
    progress: Mapped[dict] = mapped_column(JSONType, default=dict)
    methodology_version: Mapped[str] = mapped_column(String(40), default="")
    llm_review: Mapped[bool] = mapped_column(Boolean, default=False)
    overall_score: Mapped[float | None] = mapped_column(Float)
    coverage: Mapped[float | None] = mapped_column(Float)
    summary: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")


class ObligationControlMapping(Base):
    __tablename__ = "obligation_control_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("compliance_assessments.id", ondelete="CASCADE"), index=True)
    obligation_id: Mapped[int] = mapped_column(ForeignKey("regulatory_obligations.id", ondelete="CASCADE"))
    policy_section_id: Mapped[int | None] = mapped_column(ForeignKey("policy_sections.id", ondelete="CASCADE"))
    control_id: Mapped[int | None] = mapped_column(ForeignKey("internal_controls.id", ondelete="SET NULL"))
    combined_score: Mapped[float] = mapped_column(Float)
    semantic_score: Mapped[float | None] = mapped_column(Float)
    lexical_score: Mapped[float] = mapped_column(Float)
    taxonomy_score: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(40), default="hybrid")


class ComplianceFinding(TimestampMixin, Base):
    __tablename__ = "compliance_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("compliance_assessments.id", ondelete="CASCADE"), index=True)
    obligation_id: Mapped[int] = mapped_column(ForeignKey("regulatory_obligations.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(30), index=True)
    ai_status: Mapped[str] = mapped_column(String(30))  # engine output, preserved if reviewer overrides
    risk_level: Mapped[str] = mapped_column(String(20), index=True)
    risk_score: Mapped[int] = mapped_column(Integer)
    risk_detail: Mapped[dict] = mapped_column(JSONType, default=dict)
    covered_elements: Mapped[list] = mapped_column(JSONType, default=list)
    missing_elements: Mapped[list] = mapped_column(JSONType, default=list)
    evidence: Mapped[list] = mapped_column(JSONType, default=list)
    regulatory_reference: Mapped[dict] = mapped_column(JSONType, default=dict)
    rationale: Mapped[list] = mapped_column(JSONType, default=list)
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    recommendation_basis: Mapped[str] = mapped_column(String(60), default="taxonomy_rule")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    llm_opinion: Mapped[dict | None] = mapped_column(JSONType)
    reviewer_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|approved|rejected|modified
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_notes: Mapped[str] = mapped_column(Text, default="")
    obligation: Mapped[RegulatoryObligation] = relationship(lazy="selectin")


class RiskAssessment(TimestampMixin, Base):
    __tablename__ = "risk_assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(60), index=True)
    likelihood: Mapped[int] = mapped_column(Integer)
    impact: Mapped[int] = mapped_column(Integer)
    inherent_score: Mapped[int] = mapped_column(Integer)
    inherent_rating: Mapped[str] = mapped_column(String(20))
    control_effectiveness: Mapped[float] = mapped_column(Float, default=0.0)
    residual_likelihood: Mapped[int] = mapped_column(Integer)
    residual_impact: Mapped[int] = mapped_column(Integer)
    residual_score: Mapped[int] = mapped_column(Integer)
    residual_rating: Mapped[str] = mapped_column(String(20), index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="open")  # open | mitigating | accepted | closed
    mitigation: Mapped[str] = mapped_column(Text, default="")
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("compliance_findings.id", ondelete="SET NULL"))
    explanation: Mapped[dict] = mapped_column(JSONType, default=dict)
    model_version: Mapped[str] = mapped_column(String(40), default="lxi-rule-v1")
    priority_score: Mapped[float | None] = mapped_column(Float)
    history: Mapped[list] = mapped_column(JSONType, default=list)
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")
    owner: Mapped[User | None] = relationship(lazy="selectin")


class RemediationTask(TimestampMixin, Base):
    __tablename__ = "remediation_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(30))  # finding | risk | obligation | regulatory_update | audit_finding
    source_id: Mapped[int | None] = mapped_column(Integer)
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("compliance_findings.id", ondelete="SET NULL"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    priority: Mapped[str] = mapped_column(String(20), default="Medium")
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)  # open|in_progress|pending_verification|completed|cancelled
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_notes: Mapped[str] = mapped_column(Text, default="")
    verified_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    evidence_ids: Mapped[list] = mapped_column(JSONType, default=list)
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id], lazy="selectin")


class AuditRecord(TimestampMixin, Base):
    """An audit engagement (plan, scope, schedule, status)."""
    __tablename__ = "audit_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    audit_type: Mapped[str] = mapped_column(String(40))  # internal | regulatory_readiness | thematic
    scope: Mapped[str] = mapped_column(Text, default="")
    regulation_ids: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(30), default="planned")  # planned | fieldwork | reporting | closed
    lead_auditor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    planned_start: Mapped[date | None] = mapped_column(Date)
    planned_end: Mapped[date | None] = mapped_column(Date)
    summary: Mapped[str] = mapped_column(Text, default="")
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")


class AuditChecklistItem(Base):
    __tablename__ = "audit_checklist_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    audit_id: Mapped[int] = mapped_column(ForeignKey("audit_records.id", ondelete="CASCADE"), index=True)
    obligation_id: Mapped[int | None] = mapped_column(ForeignKey("regulatory_obligations.id", ondelete="SET NULL"))
    requirement: Mapped[str] = mapped_column(Text)
    expected_evidence: Mapped[list] = mapped_column(JSONType, default=list)
    basis: Mapped[str] = mapped_column(String(60), default="taxonomy_rule")
    status: Mapped[str] = mapped_column(String(30), default="not_started")  # not_started|evidence_requested|satisfactory|exception
    evidence_ids: Mapped[list] = mapped_column(JSONType, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    order_index: Mapped[int] = mapped_column(Integer, default=0)


class AuditFinding(TimestampMixin, Base):
    __tablename__ = "audit_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    audit_id: Mapped[int] = mapped_column(ForeignKey("audit_records.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20))
    root_cause: Mapped[str] = mapped_column(Text, default="")
    control_area: Mapped[str] = mapped_column(String(60), default="")
    corrective_action: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="open")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    compliance_finding_id: Mapped[int | None] = mapped_column(ForeignKey("compliance_findings.id", ondelete="SET NULL"))
    data_origin: Mapped[str] = mapped_column(String(40), default="user_created")


class EvidenceDocument(TimestampMixin, Base):
    __tablename__ = "evidence_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    mime_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(600))
    linked_type: Mapped[str | None] = mapped_column(String(40))
    linked_id: Mapped[int | None] = mapped_column(Integer)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    data_origin: Mapped[str] = mapped_column(String(40), default="user_upload")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20), default="info")
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(300))
    dedupe_key: Mapped[str | None] = mapped_column(String(200), index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_channels: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))


class AIInteraction(Base):
    __tablename__ = "ai_interactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    interaction_type: Mapped[str] = mapped_column(String(40))  # copilot | audit_assistant | gap_review | simulation
    query: Mapped[str] = mapped_column(Text)
    response: Mapped[dict] = mapped_column(JSONType, default=dict)
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(40), default="")
    groundedness: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str | None] = mapped_column(String(20))
    retrieved_chunk_ids: Mapped[list] = mapped_column(JSONType, default=list)
    injection_flags: Mapped[list] = mapped_column(JSONType, default=list)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    usage: Mapped[dict] = mapped_column(JSONType, default=dict)
    feedback: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ModelEvaluation(Base):
    __tablename__ = "model_evaluations"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_name: Mapped[str] = mapped_column(String(120))
    model_version: Mapped[str] = mapped_column(String(60))
    task: Mapped[str] = mapped_column(String(60), index=True)
    metrics: Mapped[dict] = mapped_column(JSONType, default=dict)
    dataset: Mapped[dict] = mapped_column(JSONType, default=dict)
    data_provenance: Mapped[str] = mapped_column(String(40))  # official_corpus | synthetic | developer_annotated
    notes: Mapped[str] = mapped_column(Text, default="")
    artifact_path: Mapped[str | None] = mapped_column(String(400))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    report_type: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    format: Mapped[str] = mapped_column(String(10))
    parameters: Mapped[dict] = mapped_column(JSONType, default=dict)
    file_path: Mapped[str] = mapped_column(String(600))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    checksum: Mapped[str] = mapped_column(String(64), default="")
    generated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Simulation(Base):
    __tablename__ = "simulations"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    scenario: Mapped[dict] = mapped_column(JSONType, default=dict)
    result: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    data_origin: Mapped[str] = mapped_column(String(40), default="hypothetical_simulation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SystemActivityLog(Base):
    """Append-only audit trail of security- and compliance-relevant actions."""
    __tablename__ = "system_activity_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(60))
    details: Mapped[dict] = mapped_column(JSONType, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(20), default="success")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


TENANT_TABLES = [
    "users", "organization_policies", "policy_documents", "policy_sections", "internal_controls",
    "organization_obligations", "compliance_assessments", "obligation_control_mappings", "compliance_findings",
    "risk_assessments", "remediation_tasks", "audit_records", "audit_checklist_items", "audit_findings",
    "evidence_documents", "notifications", "conversations", "ai_interactions", "reports", "simulations",
]
