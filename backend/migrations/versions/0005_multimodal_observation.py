"""Store owner-facing multimodal observations separately from pain estimates."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    if "observation" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("analyses")}:
        op.add_column("analyses", sa.Column("observation", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("analyses") as batch:
        batch.drop_column("observation")
