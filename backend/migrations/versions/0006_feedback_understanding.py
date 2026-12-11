"""Persist optional owner understanding feedback."""
from alembic import op
import sqlalchemy as sa
revision="0006"
down_revision="0005"
branch_labels=None
depends_on=None
def upgrade():
    op.add_column("feedback",sa.Column("understands_result",sa.Boolean(),nullable=True))
def downgrade():
    with op.batch_alter_table("feedback") as batch:batch.drop_column("understands_result")
