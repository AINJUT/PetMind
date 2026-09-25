"""Add analysis job leases."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE analysisstatus ADD VALUE IF NOT EXISTS 'dispatching'")
        op.execute("ALTER TYPE analysisstatus ADD VALUE IF NOT EXISTS 'cancelled'")
    inspector = sa.inspect(op.get_bind())
    existing = {item["name"] for item in inspector.get_columns("analyses")}
    with op.batch_alter_table("analyses") as batch:
        if "lease_owner" not in existing:
            batch.add_column(sa.Column("lease_owner", sa.String(80)))
        if "lease_expires_at" not in existing:
            batch.add_column(sa.Column("lease_expires_at", sa.DateTime(timezone=True)))

def downgrade():
    with op.batch_alter_table("analyses") as batch:
        batch.drop_column("lease_expires_at")
        batch.drop_column("lease_owner")
