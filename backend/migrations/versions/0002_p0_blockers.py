"""Upgrade pre-Alembic installations with Provider persistence."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ANALYSIS_COLUMNS = {
    "quality_checks": sa.JSON(),
    "contract_version": sa.String(40),
    "provider_trace_id": sa.String(120),
    "inference_ms": sa.Integer(),
}

def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = {item["name"] for item in inspector.get_columns("analyses")}
    with op.batch_alter_table("analyses") as batch:
        for name, column_type in ANALYSIS_COLUMNS.items():
            if name not in existing:
                batch.add_column(sa.Column(name, column_type, nullable=True))
    if "provider_deliveries" not in inspector.get_table_names():
        op.create_table(
            "provider_deliveries",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("analysis_id", sa.String(36), sa.ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(80), nullable=False),
            sa.Column("delivery_id", sa.String(120), nullable=False),
            sa.Column("payload_sha256", sa.String(64), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("provider", "delivery_id", name="uq_provider_delivery"),
        )
        op.create_index("ix_provider_deliveries_analysis_id", "provider_deliveries", ["analysis_id"])

def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "provider_deliveries" in inspector.get_table_names():
        op.drop_table("provider_deliveries")
    existing = {item["name"] for item in inspector.get_columns("analyses")}
    with op.batch_alter_table("analyses") as batch:
        for name in ANALYSIS_COLUMNS:
            if name in existing:
                batch.drop_column(name)
