"""Add consent, cleanup jobs, and worker heartbeat tables."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "analysis_consents" not in tables:
        op.create_table(
            "analysis_consents",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cat_id", sa.String(36), sa.ForeignKey("cats.id", ondelete="CASCADE"), nullable=False),
            sa.Column("media_id", sa.String(36), sa.ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("analysis_id", sa.String(36), sa.ForeignKey("analyses.id", ondelete="SET NULL"), nullable=True, unique=True),
            sa.Column("purpose", sa.String(40), nullable=False, server_default="analysis"),
            sa.Column("policy_version", sa.String(40), nullable=False),
            sa.Column("source", sa.String(40), nullable=False),
            sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True)),
            sa.Column("revoked_at", sa.DateTime(timezone=True)),
        )
        op.create_index("ix_analysis_consents_user_id", "analysis_consents", ["user_id"])
        op.create_index("ix_analysis_consents_cat_id", "analysis_consents", ["cat_id"])
        op.create_index("ix_analysis_consents_media_id", "analysis_consents", ["media_id"])
    if "storage_deletion_jobs" not in tables:
        op.create_table(
            "storage_deletion_jobs",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("object_key", sa.String(300), nullable=False, unique=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
            sa.Column("last_error", sa.String(500)),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_storage_deletion_jobs_object_key", "storage_deletion_jobs", ["object_key"])
        op.create_index("ix_storage_deletion_jobs_next_attempt_at", "storage_deletion_jobs", ["next_attempt_at"])
        op.create_index("ix_storage_deletion_jobs_status", "storage_deletion_jobs", ["status"])
    if "worker_heartbeats" not in tables:
        op.create_table(
            "worker_heartbeats",
            sa.Column("worker_id", sa.String(80), primary_key=True),
            sa.Column("role", sa.String(40), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("details", sa.JSON()),
        )
        op.create_index("ix_worker_heartbeats_role", "worker_heartbeats", ["role"])
        op.create_index("ix_worker_heartbeats_last_seen_at", "worker_heartbeats", ["last_seen_at"])


def downgrade():
    op.drop_table("worker_heartbeats")
    op.drop_table("storage_deletion_jobs")
    op.drop_table("analysis_consents")
