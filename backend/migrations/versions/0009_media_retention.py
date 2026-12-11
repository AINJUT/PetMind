from alembic import op
import sqlalchemy as sa
revision='0009'
down_revision='0008'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('training_samples',
        sa.Column('id',sa.String(length=36),primary_key=True,nullable=False),
        sa.Column('source_media_id',sa.String(length=36),sa.ForeignKey('media_assets.id',ondelete='SET NULL'),nullable=True),
        sa.Column('user_id',sa.String(length=36),sa.ForeignKey('users.id',ondelete='SET NULL'),nullable=True),
        sa.Column('object_key',sa.String(length=300),unique=True,nullable=False),
        sa.Column('expires_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('state',sa.String(length=30),nullable=False),
        sa.Column('annotation_source',sa.String(length=40),nullable=False),
        sa.Column('annotation',sa.JSON(),nullable=True),
        sa.Column('consent_version',sa.String(length=40),nullable=False))
    op.create_index('ix_training_samples_source_media_id','training_samples',['source_media_id'])
    op.create_index('ix_training_samples_user_id','training_samples',['user_id'])
    op.create_index('ix_training_samples_expires_at','training_samples',['expires_at'])
    op.create_table('training_batch_memberships',
        sa.Column('id',sa.String(length=36),primary_key=True,nullable=False),
        sa.Column('sample_id',sa.String(length=36),sa.ForeignKey('training_samples.id',ondelete='SET NULL'),nullable=True),
        sa.Column('batch_id',sa.String(length=100),nullable=False),
        sa.Column('model_version',sa.String(length=100),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_training_batch_memberships_sample_id','training_batch_memberships',['sample_id'])
    op.add_column('analyses',sa.Column('records_expire_at',sa.DateTime(timezone=True),nullable=True))
    op.create_index('ix_analyses_records_expire_at','analyses',['records_expire_at'])
    op.add_column('analyses',sa.Column('image_expired',sa.Boolean(),nullable=False,server_default=sa.false()))
    op.add_column('media_assets',sa.Column('expires_at',sa.DateTime(timezone=True),nullable=True))
    op.create_index('ix_media_assets_expires_at','media_assets',['expires_at'])
    op.add_column('media_assets',sa.Column('training_policy_version',sa.String(length=40),nullable=True))

def downgrade():
    with op.batch_alter_table('media_assets') as batch:batch.drop_column('training_policy_version')
    op.drop_index('ix_media_assets_expires_at',table_name='media_assets')
    with op.batch_alter_table('media_assets') as batch:batch.drop_column('expires_at')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('image_expired')
    op.drop_index('ix_analyses_records_expire_at',table_name='analyses')
    with op.batch_alter_table('analyses') as batch:batch.drop_column('records_expire_at')
    op.drop_table('training_batch_memberships')
    op.drop_table('training_samples')
