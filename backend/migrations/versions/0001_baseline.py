"""Immutable schema snapshot from commit c53efdf."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

metadata = sa.MetaData()
userkind = sa.Enum("guest", "registered", name="userkind")
mediastatus = sa.Enum("reserved", "uploaded", "deleted", name="mediastatus")
usagescope = sa.Enum("analysis_only", "training_opt_in", name="usagescope")
analysisstatus = sa.Enum("queued", "awaiting_provider", "processing", "succeeded", "unable", "failed", name="analysisstatus")
risklevel = sa.Enum("low", "medium", "high", name="risklevel")
feedbackagreement = sa.Enum("agree", "disagree", "uncertain", name="feedbackagreement")
vetvisit = sa.Enum("no", "yes", "undisclosed", name="vetvisit")

sa.Table("users", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("kind", userkind, nullable=False), sa.Column("email", sa.String(254)),
    sa.Column("password_hash", sa.String(256)), sa.Column("training_consent", sa.Boolean(), nullable=False),
    sa.Column("training_consent_at", sa.DateTime(timezone=True)),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("deleted_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("email"), sa.Index("ix_users_email", "email"))
sa.Table("sessions", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    sa.Column("token_hash", sa.String(64), nullable=False), sa.Column("refresh_token_hash", sa.String(64), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("user_agent", sa.String(300)),
    sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("revoked_at", sa.DateTime(timezone=True)), sa.UniqueConstraint("token_hash"), sa.UniqueConstraint("refresh_token_hash"),
    sa.Index("ix_sessions_user_id", "user_id"), sa.Index("ix_sessions_token_hash", "token_hash"),
    sa.Index("ix_sessions_refresh_token_hash", "refresh_token_hash"))
sa.Table("cats", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    sa.Column("name", sa.String(80), nullable=False), sa.Column("sex", sa.String(20), nullable=False),
    sa.Column("birth_date", sa.Date(), nullable=False), sa.Column("breed", sa.String(100)),
    sa.Column("coat_color", sa.String(60)), sa.Column("coat_length", sa.String(20)), sa.Column("neutered", sa.Boolean()),
    sa.Column("weight_kg", sa.Numeric(5, 2)), sa.Column("chronic_conditions", sa.Text()), sa.Column("recent_surgery", sa.Text()),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="ck_cat_weight_positive"), sa.Index("ix_cats_user_id", "user_id"))
sa.Table("media_assets", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    sa.Column("cat_id", sa.String(36), sa.ForeignKey("cats.id", ondelete="CASCADE"), nullable=False),
    sa.Column("object_key", sa.String(300), nullable=False, unique=True), sa.Column("content_type", sa.String(80), nullable=False),
    sa.Column("byte_size", sa.Integer(), nullable=False), sa.Column("sha256", sa.String(64)),
    sa.Column("upload_token_hash", sa.String(64), unique=True), sa.Column("usage_scope", usagescope, nullable=False),
    sa.Column("status", mediastatus, nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("uploaded_at", sa.DateTime(timezone=True)), sa.Column("deleted_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("byte_size > 0 AND byte_size <= 8388608", name="ck_media_size"),
    sa.Index("ix_media_assets_user_id", "user_id"), sa.Index("ix_media_assets_cat_id", "cat_id"))
sa.Table("analyses", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    sa.Column("cat_id", sa.String(36), sa.ForeignKey("cats.id", ondelete="CASCADE"), nullable=False),
    sa.Column("media_id", sa.String(36), sa.ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=False),
    sa.Column("client_request_id", sa.String(100), nullable=False), sa.Column("status", analysisstatus, nullable=False),
    sa.Column("provider", sa.String(80), nullable=False), sa.Column("provider_job_id", sa.String(120)),
    sa.Column("attempt_count", sa.Integer(), nullable=False), sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("processing_started_at", sa.DateTime(timezone=True)), sa.Column("simulated", sa.Boolean(), nullable=False),
    sa.Column("quality_score", sa.Integer()), sa.Column("pain_score", sa.Numeric(6, 5)),
    sa.Column("risk_level", risklevel), sa.Column("confidence", sa.Numeric(6, 5)), sa.Column("explanation", sa.Text()),
    sa.Column("failure_code", sa.String(80)), sa.Column("model_version", sa.String(100)), sa.Column("dataset_version", sa.String(100)),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("completed_at", sa.DateTime(timezone=True)),
    sa.UniqueConstraint("user_id", "client_request_id", name="uq_analysis_user_request"),
    sa.CheckConstraint("quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)", name="ck_analysis_quality"),
    sa.CheckConstraint("pain_score IS NULL OR (pain_score >= 0 AND pain_score <= 1)", name="ck_analysis_pain"),
    sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_analysis_confidence"),
    sa.Index("ix_analyses_user_id", "user_id"), sa.Index("ix_analyses_cat_id", "cat_id"),
    sa.Index("ix_analyses_media_id", "media_id"), sa.Index("ix_analysis_cat_created", "cat_id", "created_at"))
sa.Table("fgs_results", metadata,
    sa.Column("analysis_id", sa.String(36), sa.ForeignKey("analyses.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("ear_score", sa.Integer(), nullable=False), sa.Column("orbital_score", sa.Integer(), nullable=False),
    sa.Column("muzzle_score", sa.Integer(), nullable=False), sa.Column("whisker_score", sa.Integer(), nullable=False),
    sa.Column("head_score", sa.Integer(), nullable=False),
    sa.CheckConstraint("ear_score BETWEEN 0 AND 2", name="ck_fgs_ear"),
    sa.CheckConstraint("orbital_score BETWEEN 0 AND 2", name="ck_fgs_orbital"),
    sa.CheckConstraint("muzzle_score BETWEEN 0 AND 2", name="ck_fgs_muzzle"),
    sa.CheckConstraint("whisker_score BETWEEN 0 AND 2", name="ck_fgs_whisker"),
    sa.CheckConstraint("head_score BETWEEN 0 AND 2", name="ck_fgs_head"))
sa.Table("feedback", metadata,
    sa.Column("analysis_id", sa.String(36), sa.ForeignKey("analyses.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("agreement", feedbackagreement, nullable=False), sa.Column("vet_visit", vetvisit, nullable=False),
    sa.Column("note", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))


def upgrade():
    metadata.create_all(bind=op.get_bind())


def downgrade():
    metadata.drop_all(bind=op.get_bind())
