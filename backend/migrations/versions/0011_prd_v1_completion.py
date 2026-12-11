"""Complete PRD V1 profile, telemetry, and terminal-state persistence.

The migration only uses portable columns/tables for SQLite, MySQL, and
PostgreSQL.  Native enum extension is needed only on MySQL/PostgreSQL because
SQLite stores these SQLAlchemy enums as text.
"""

from alembic import op
import sqlalchemy as sa


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _extend_native_enums() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute("ALTER TYPE risklevel ADD VALUE IF NOT EXISTS 'unable'")
        op.execute("ALTER TYPE feedbackagreement ADD VALUE IF NOT EXISTS 'unsure'")
        op.execute("ALTER TYPE vetvisit ADD VALUE IF NOT EXISTS 'skip'")
    elif dialect == "mysql":
        op.alter_column(
            "analyses", "risk_level",
            existing_type=sa.Enum("low", "medium", "high", name="risklevel"),
            type_=sa.Enum("low", "medium", "high", "unable", name="risklevel"),
            existing_nullable=True,
        )
        op.alter_column(
            "feedback", "agreement",
            existing_type=sa.Enum("agree", "disagree", "uncertain", name="feedbackagreement"),
            type_=sa.Enum("agree", "disagree", "unsure", "uncertain", name="feedbackagreement"),
            existing_nullable=False,
        )
        op.alter_column(
            "feedback", "vet_visit",
            existing_type=sa.Enum("no", "yes", "undisclosed", name="vetvisit"),
            type_=sa.Enum("no", "yes", "skip", "undisclosed", name="vetvisit"),
            existing_nullable=False,
        )


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cat_columns = {column["name"] for column in inspector.get_columns("cats")}
    with op.batch_alter_table("cats") as batch:
        if "age_months" not in cat_columns:
            batch.add_column(sa.Column("age_months", sa.Integer(), nullable=True))
            batch.create_check_constraint(
                "ck_cats_age_months_range", "age_months IS NULL OR (age_months >= 0 AND age_months <= 360)"
            )
        # Exact dates are optional when an owner provides an approximate age.
        batch.alter_column("birth_date", existing_type=sa.Date(), nullable=True)
    _extend_native_enums()
    if "telemetry_events" not in inspector.get_table_names():
        op.create_table(
            "telemetry_events",
            sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cat_id", sa.String(length=36), sa.ForeignKey("cats.id", ondelete="SET NULL"), nullable=True),
            sa.Column("analysis_id", sa.String(length=36), sa.ForeignKey("analyses.id", ondelete="SET NULL"), nullable=True),
            sa.Column("event_name", sa.String(length=64), nullable=False),
            sa.Column("metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_telemetry_events_user_id", "telemetry_events", ["user_id"])
        op.create_index("ix_telemetry_events_cat_id", "telemetry_events", ["cat_id"])
        op.create_index("ix_telemetry_events_analysis_id", "telemetry_events", ["analysis_id"])
        op.create_index("ix_telemetry_events_event_name", "telemetry_events", ["event_name"])
        op.create_index("ix_telemetry_events_created_at", "telemetry_events", ["created_at"])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "telemetry_events" in inspector.get_table_names():
        op.drop_table("telemetry_events")
    cat_columns = {column["name"] for column in inspector.get_columns("cats")}
    if "age_months" in cat_columns:
        # A pre-0011 schema requires a date; preserve rows by using the
        # downgrade date rather than discarding a profile.
        op.execute("UPDATE cats SET birth_date = CURRENT_DATE WHERE birth_date IS NULL")
        with op.batch_alter_table("cats") as batch:
            batch.drop_constraint("ck_cats_age_months_range", type_="check")
            batch.drop_column("age_months")
            batch.alter_column("birth_date", existing_type=sa.Date(), nullable=False)
