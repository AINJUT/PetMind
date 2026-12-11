import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserKind(str, enum.Enum):
    guest = "guest"
    registered = "registered"


class MediaStatus(str, enum.Enum):
    reserved = "reserved"
    uploaded = "uploaded"
    deleted = "deleted"


class UsageScope(str, enum.Enum):
    analysis_only = "analysis_only"
    training_opt_in = "training_opt_in"


class AnalysisStatus(str, enum.Enum):
    queued = "queued"
    dispatching = "dispatching"
    awaiting_provider = "awaiting_provider"
    processing = "processing"
    succeeded = "succeeded"
    unable = "unable"
    failed = "failed"
    cancelled = "cancelled"


class RiskLevel(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    unable = "unable"


class FeedbackAgreement(str, enum.Enum):
    agree = "agree"
    disagree = "disagree"
    unsure = "unsure"
    # Retained to deserialize records written by the earlier API contract.
    uncertain = "uncertain"


class VetVisit(str, enum.Enum):
    no = "no"
    yes = "yes"
    skip = "skip"
    # Retained to deserialize records written by the earlier API contract.
    undisclosed = "undisclosed"


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[UserKind] = mapped_column(Enum(UserKind), default=UserKind.guest)
    email: Mapped[Optional[str]] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[Optional[str]] = mapped_column(String(256))
    training_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    training_consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    sessions: Mapped[List["Session"]] = relationship(cascade="all, delete-orphan")
    cats: Mapped[List["Cat"]] = relationship(cascade="all, delete-orphan")


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[Optional[str]] = mapped_column(String(300))
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Cat(Base):
    __tablename__ = "cats"
    __table_args__ = (CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="ck_cat_weight_positive"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    sex: Mapped[str] = mapped_column(String(20))
    # A new owner can know an approximate age without knowing an exact birthday.
    # At least one of birth_date/age_months is enforced at the API boundary so
    # older records and imports remain compatible.
    birth_date: Mapped[Optional[date]] = mapped_column(Date)
    age_months: Mapped[Optional[int]] = mapped_column(Integer)
    breed: Mapped[Optional[str]] = mapped_column(String(100))
    coat_color: Mapped[Optional[str]] = mapped_column(String(60))
    coat_length: Mapped[Optional[str]] = mapped_column(String(20))
    neutered: Mapped[Optional[bool]] = mapped_column(Boolean)
    weight_kg: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2))
    chronic_conditions: Mapped[Optional[str]] = mapped_column(Text)
    recent_surgery: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    media: Mapped[List["MediaAsset"]] = relationship(cascade="all, delete-orphan")
    analyses: Mapped[List["Analysis"]] = relationship(cascade="all, delete-orphan")


class MediaAsset(Base):
    __tablename__ = "media_assets"
    __table_args__ = (CheckConstraint("byte_size > 0 AND byte_size <= 8388608", name="ck_media_size"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cat_id: Mapped[str] = mapped_column(ForeignKey("cats.id", ondelete="CASCADE"), index=True)
    object_key: Mapped[str] = mapped_column(String(300), unique=True)
    content_type: Mapped[str] = mapped_column(String(80))
    byte_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[Optional[str]] = mapped_column(String(64))
    upload_token_hash: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    usage_scope: Mapped[UsageScope] = mapped_column(Enum(UsageScope), default=UsageScope.analysis_only)
    status: Mapped[MediaStatus] = mapped_column(Enum(MediaStatus), default=MediaStatus.reserved)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),index=True)
    training_policy_version: Mapped[Optional[str]] = mapped_column(String(40))
    uploaded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class AnalysisConsent(Base):
    __tablename__ = "analysis_consents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cat_id: Mapped[str] = mapped_column(ForeignKey("cats.id", ondelete="CASCADE"), index=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("media_assets.id", ondelete="CASCADE"), unique=True, index=True)
    analysis_id: Mapped[Optional[str]] = mapped_column(ForeignKey("analyses.id", ondelete="SET NULL"), unique=True)
    purpose: Mapped[str] = mapped_column(String(40), default="analysis")
    policy_version: Mapped[str] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(40))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Analysis(Base):
    __tablename__ = "analyses"
    __table_args__ = (
        UniqueConstraint("user_id", "client_request_id", name="uq_analysis_user_request"),
        Index("ix_analysis_cat_created", "cat_id", "created_at"),
        CheckConstraint("quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)", name="ck_analysis_quality"),
        CheckConstraint("pain_score IS NULL OR (pain_score >= 0 AND pain_score <= 1)", name="ck_analysis_pain"),
        CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_analysis_confidence"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cat_id: Mapped[str] = mapped_column(ForeignKey("cats.id", ondelete="CASCADE"), index=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("media_assets.id", ondelete="CASCADE"), index=True)
    client_request_id: Mapped[str] = mapped_column(String(100))
    status: Mapped[AnalysisStatus] = mapped_column(Enum(AnalysisStatus), default=AnalysisStatus.awaiting_provider)
    provider: Mapped[str] = mapped_column(String(80), default="reserved")
    provider_job_id: Mapped[Optional[str]] = mapped_column(String(120))
    records_expire_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),index=True)
    image_expired: Mapped[bool] = mapped_column(Boolean,default=False)
    deadline_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cache_source_id: Mapped[Optional[str]] = mapped_column(String(36))
    source_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    request_model: Mapped[Optional[str]] = mapped_column(String(100))
    marker_rule_version: Mapped[Optional[str]] = mapped_column(String(60))
    force_reanalysis: Mapped[bool] = mapped_column(Boolean,default=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processing_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[Optional[str]] = mapped_column(String(80))
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    quality_score: Mapped[Optional[int]] = mapped_column(Integer)
    pain_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 5))
    risk_level: Mapped[Optional[RiskLevel]] = mapped_column(Enum(RiskLevel))
    confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 5))
    quality_checks: Mapped[Optional[dict]] = mapped_column(JSON)
    explanation: Mapped[Optional[str]] = mapped_column(Text)
    observation: Mapped[Optional[dict]] = mapped_column(JSON)
    failure_code: Mapped[Optional[str]] = mapped_column(String(80))
    model_version: Mapped[Optional[str]] = mapped_column(String(100))
    dataset_version: Mapped[Optional[str]] = mapped_column(String(100))
    contract_version: Mapped[Optional[str]] = mapped_column(String(40))
    provider_trace_id: Mapped[Optional[str]] = mapped_column(String(120))
    inference_ms: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    fgs: Mapped[Optional["FGSResult"]] = relationship(cascade="all, delete-orphan", uselist=False)
    feedback: Mapped[Optional["Feedback"]] = relationship(cascade="all, delete-orphan", uselist=False)
    deliveries: Mapped[List["ProviderDelivery"]] = relationship(cascade="all, delete-orphan")


class ProviderDelivery(Base):
    __tablename__ = "provider_deliveries"
    __table_args__ = (UniqueConstraint("provider", "delivery_id", name="uq_provider_delivery"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(80))
    delivery_id: Mapped[str] = mapped_column(String(120))
    payload_sha256: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FGSResult(Base):
    __tablename__ = "fgs_results"
    __table_args__ = (
        CheckConstraint("ear_score BETWEEN 0 AND 2", name="ck_fgs_ear"),
        CheckConstraint("orbital_score BETWEEN 0 AND 2", name="ck_fgs_orbital"),
        CheckConstraint("muzzle_score BETWEEN 0 AND 2", name="ck_fgs_muzzle"),
        CheckConstraint("whisker_score BETWEEN 0 AND 2", name="ck_fgs_whisker"),
        CheckConstraint("head_score BETWEEN 0 AND 2", name="ck_fgs_head"),
    )
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), primary_key=True)
    ear_score: Mapped[int] = mapped_column(Integer)
    orbital_score: Mapped[int] = mapped_column(Integer)
    muzzle_score: Mapped[int] = mapped_column(Integer)
    whisker_score: Mapped[int] = mapped_column(Integer)
    head_score: Mapped[int] = mapped_column(Integer)


class Feedback(Base):
    __tablename__ = "feedback"
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), primary_key=True)
    agreement: Mapped[FeedbackAgreement] = mapped_column(Enum(FeedbackAgreement))
    vet_visit: Mapped[VetVisit] = mapped_column(Enum(VetVisit), default=VetVisit.undisclosed)
    note: Mapped[Optional[str]] = mapped_column(Text)
    understands_result: Mapped[Optional[bool]] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TelemetryEvent(Base):
    """Product telemetry deliberately separated from clinical observations.

    The table stores only the product event and optional, user-scoped context;
    no image bytes or model output are copied into telemetry metadata.
    """

    __tablename__ = "telemetry_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cat_id: Mapped[Optional[str]] = mapped_column(ForeignKey("cats.id", ondelete="SET NULL"), index=True)
    analysis_id: Mapped[Optional[str]] = mapped_column(ForeignKey("analyses.id", ondelete="SET NULL"), index=True)
    event_name: Mapped[str] = mapped_column(String(64), index=True)
    event_metadata: Mapped[Optional[dict]] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class StorageDeletionJob(Base):
    __tablename__ = "storage_deletion_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    object_key: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(500))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    worker_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    role: Mapped[str] = mapped_column(String(40), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON)


class PilotCampaign(Base):
    __tablename__ = 'pilot_campaigns'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default='private-pilot')
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    owner_name: Mapped[Optional[str]] = mapped_column(String(100))
    paused: Mapped[bool] = mapped_column(Boolean, default=True)
    pause_reason: Mapped[Optional[str]] = mapped_column(String(300))
    invite_count: Mapped[int] = mapped_column(Integer, default=0)
    quota_used: Mapped[int] = mapped_column(Integer, default=0)
    quota_limit: Mapped[int] = mapped_column(Integer, default=200)
    budget_limit: Mapped[Decimal] = mapped_column(Numeric(14,6), default=Decimal('100'))
    budget_occupied: Mapped[Decimal] = mapped_column(Numeric(14,6), default=Decimal('0'))


class PilotInvite(Base):
    __tablename__ = 'pilot_invites'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254),unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey('users.id',ondelete='SET NULL'),unique=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    quota_used: Mapped[int] = mapped_column(Integer,default=0)
    quota_limit: Mapped[int] = mapped_column(Integer,default=20)
    understands_result: Mapped[Optional[bool]] = mapped_column(Boolean)


class PilotQuotaReservation(Base):
    __tablename__ = 'pilot_quota_reservations'
    analysis_id: Mapped[str] = mapped_column(String(36),primary_key=True)
    invite_id: Mapped[str] = mapped_column(ForeignKey('pilot_invites.id'))
    state: Mapped[str] = mapped_column(String(20),default='held')
    outcome: Mapped[Optional[str]] = mapped_column(String(30))


class PilotBudgetReservation(Base):
    __tablename__ = 'pilot_budget_reservations'
    analysis_id: Mapped[str] = mapped_column(String(36),primary_key=True)
    ceiling_cny: Mapped[Decimal] = mapped_column(Numeric(14,6))
    pricing_version: Mapped[str] = mapped_column(String(200))
    actual_cny: Mapped[Optional[Decimal]] = mapped_column(Numeric(14,6))
    state: Mapped[str] = mapped_column(String(20),default='held')
    evidence: Mapped[Optional[str]] = mapped_column(String(500))


class PilotAttempt(Base):
    __tablename__ = 'pilot_attempts'
    id: Mapped[str] = mapped_column(String(120),primary_key=True)
    analysis_id: Mapped[str] = mapped_column(String(36),index=True)
    usage: Mapped[Optional[dict]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow)


class TrainingSample(Base):
    __tablename__='training_samples'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=new_id)
    source_media_id: Mapped[Optional[str]] = mapped_column(ForeignKey('media_assets.id',ondelete='SET NULL'),index=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey('users.id',ondelete='SET NULL'),index=True)
    object_key: Mapped[str] = mapped_column(String(300),unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),index=True)
    state: Mapped[str] = mapped_column(String(30),default='pending_review')
    annotation_source: Mapped[str] = mapped_column(String(40),default='model_unvalidated')
    annotation: Mapped[Optional[dict]] = mapped_column(JSON)
    consent_version: Mapped[str] = mapped_column(String(40),default='pilot-training-v1')

class TrainingBatchMembership(Base):
    __tablename__='training_batch_memberships'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=new_id)
    sample_id: Mapped[Optional[str]] = mapped_column(ForeignKey('training_samples.id',ondelete='SET NULL'),index=True)
    batch_id: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utcnow)
