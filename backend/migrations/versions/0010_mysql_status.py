"""Extend native MySQL task states without changing historical migrations."""
from alembic import op
import sqlalchemy as sa
revision='0010'
down_revision='0009'
branch_labels=None
depends_on=None

def upgrade():
    if op.get_bind().dialect.name=='mysql':
        op.alter_column('analyses','status',existing_type=sa.Enum('queued','awaiting_provider','processing','succeeded','unable','failed'),type_=sa.Enum('queued','awaiting_provider','processing','succeeded','unable','failed','dispatching','cancelled'),existing_nullable=False)

def downgrade():
    if op.get_bind().dialect.name=='mysql':
        op.execute("UPDATE analyses SET status='failed' WHERE status IN ('dispatching','cancelled')")
        op.alter_column('analyses','status',existing_type=sa.Enum('queued','awaiting_provider','processing','succeeded','unable','failed','dispatching','cancelled'),type_=sa.Enum('queued','awaiting_provider','processing','succeeded','unable','failed'),existing_nullable=False)
