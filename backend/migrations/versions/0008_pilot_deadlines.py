from alembic import op
import sqlalchemy as sa
revision='0008'
down_revision='0007'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('analyses',sa.Column('deadline_at',sa.DateTime(timezone=True),nullable=True))
    op.add_column('analyses',sa.Column('cache_source_id',sa.String(length=36),nullable=True))
    op.add_column('analyses',sa.Column('source_completed_at',sa.DateTime(timezone=True),nullable=True))
    op.add_column('analyses',sa.Column('request_model',sa.String(length=100),nullable=True))
    op.add_column('analyses',sa.Column('marker_rule_version',sa.String(length=60),nullable=True))
    op.add_column('analyses',sa.Column('force_reanalysis',sa.Boolean(),nullable=False,server_default=sa.false()))

def downgrade():
    with op.batch_alter_table('analyses') as batch:batch.drop_column('force_reanalysis')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('marker_rule_version')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('request_model')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('source_completed_at')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('cache_source_id')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('deadline_at')
