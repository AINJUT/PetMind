from alembic import op
import sqlalchemy as sa
revision='0007'
down_revision='0006'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('pilot_campaigns',
        sa.Column('id',sa.String(length=40),primary_key=True,nullable=False),
        sa.Column('starts_at',sa.DateTime(timezone=True),nullable=True),
        sa.Column('ends_at',sa.DateTime(timezone=True),nullable=True),
        sa.Column('owner_name',sa.String(length=100),nullable=True),
        sa.Column('paused',sa.Boolean(),nullable=False),
        sa.Column('pause_reason',sa.String(length=300),nullable=True),
        sa.Column('invite_count',sa.Integer(),nullable=False),
        sa.Column('quota_used',sa.Integer(),nullable=False),
        sa.Column('quota_limit',sa.Integer(),nullable=False),
        sa.Column('budget_limit',sa.Numeric(precision=14, scale=6),nullable=False),
        sa.Column('budget_occupied',sa.Numeric(precision=14, scale=6),nullable=False))
    op.create_table('pilot_invites',
        sa.Column('id',sa.String(length=36),primary_key=True,nullable=False),
        sa.Column('email',sa.String(length=254),unique=True,nullable=False),
        sa.Column('token_hash',sa.String(length=64),unique=True,nullable=False),
        sa.Column('user_id',sa.String(length=36),sa.ForeignKey('users.id',ondelete='SET NULL'),unique=True,nullable=True),
        sa.Column('claimed_at',sa.DateTime(timezone=True),nullable=True),
        sa.Column('quota_used',sa.Integer(),nullable=False),
        sa.Column('quota_limit',sa.Integer(),nullable=False),
        sa.Column('understands_result',sa.Boolean(),nullable=True))
    op.create_table('pilot_quota_reservations',
        sa.Column('analysis_id',sa.String(length=36),primary_key=True,nullable=False),
        sa.Column('invite_id',sa.String(length=36),sa.ForeignKey('pilot_invites.id',ondelete=None),nullable=False),
        sa.Column('state',sa.String(length=20),nullable=False),
        sa.Column('outcome',sa.String(length=30),nullable=True))
    op.create_table('pilot_budget_reservations',
        sa.Column('analysis_id',sa.String(length=36),primary_key=True,nullable=False),
        sa.Column('ceiling_cny',sa.Numeric(precision=14, scale=6),nullable=False),
        sa.Column('pricing_version',sa.String(length=200),nullable=False),
        sa.Column('actual_cny',sa.Numeric(precision=14, scale=6),nullable=True),
        sa.Column('state',sa.String(length=20),nullable=False),
        sa.Column('evidence',sa.String(length=500),nullable=True))
    op.create_table('pilot_attempts',
        sa.Column('id',sa.String(length=120),primary_key=True,nullable=False),
        sa.Column('analysis_id',sa.String(length=36),nullable=False),
        sa.Column('usage',sa.JSON(),nullable=True),
        sa.Column('status',sa.String(length=40),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_pilot_attempts_analysis_id','pilot_attempts',['analysis_id'])

def downgrade():
    op.drop_table('pilot_attempts')
    op.drop_table('pilot_budget_reservations')
    op.drop_table('pilot_quota_reservations')
    op.drop_table('pilot_invites')
    op.drop_table('pilot_campaigns')
