"""Guest identities, opt-in product analytics, and candidate feedback."""

from alembic import op
import sqlalchemy as sa

revision = "guest_product_analytics"
down_revision = "add_interview_language"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.alter_column("email", existing_type=sa.String(320), existing_nullable=False, nullable=True)
        batch.alter_column("password_hash", existing_type=sa.String(255), existing_nullable=False, nullable=True)
        batch.add_column(sa.Column("is_guest", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("guest_created_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("registered_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE users SET registered_at = created_at")
    op.create_table(
        "analytics_visitors",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    with op.batch_alter_table("interviews") as batch:
        batch.add_column(sa.Column("question_limit", sa.Integer()))
        batch.add_column(sa.Column("analytics_visitor_id", sa.Uuid()))
        batch.create_foreign_key("fk_interviews_analytics_visitor", "analytics_visitors", ["analytics_visitor_id"], ["id"], ondelete="SET NULL")
        batch.add_column(sa.Column("analytics_device", sa.String(12)))
        batch.add_column(sa.Column("analytics_role", sa.String(60)))
        batch.add_column(sa.Column("analytics_actor", sa.String(12)))
    with op.batch_alter_table("analytics_events") as batch:
        batch.add_column(sa.Column("visitor_id", sa.Uuid()))
        batch.create_foreign_key("fk_events_analytics_visitor", "analytics_visitors", ["visitor_id"], ["id"], ondelete="CASCADE")
        batch.create_index("ix_analytics_events_visitor_id", ["visitor_id"])
        batch.create_index("ix_product_events_time", ["event_timestamp", "event_name"])
        batch.add_column(sa.Column("actor_kind", sa.String(12)))
        batch.add_column(sa.Column("device_category", sa.String(12)))
        batch.add_column(sa.Column("role_category", sa.String(60)))
        batch.add_column(sa.Column("duration_seconds", sa.Integer()))
        batch.add_column(sa.Column("error_category", sa.String(40)))
    op.create_table(
        "product_feedback",
        sa.Column("interview_id", sa.Uuid(), sa.ForeignKey("interviews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("satisfaction", sa.Integer(), nullable=False),
        sa.Column("voice_quality", sa.Integer()),
        sa.Column("interviewer_quality", sa.Integer()),
        sa.Column("problems", sa.JSON(), nullable=False),
        sa.Column("suggestions", sa.Text()),
        sa.Column("contact_email", sa.String(320)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_product_feedback_created_at", "product_feedback", ["created_at"])


def downgrade():
    users = sa.table("users", sa.column("is_guest", sa.Boolean()))
    if op.get_bind().scalar(sa.select(sa.func.count()).select_from(users).where(users.c.is_guest)):
        raise RuntimeError("The previous schema requires credentials for every user. Convert or remove guest accounts first.")
    op.drop_table("product_feedback")
    with op.batch_alter_table("analytics_events") as batch:
        batch.drop_index("ix_analytics_events_visitor_id")
        batch.drop_index("ix_product_events_time")
        batch.drop_constraint("fk_events_analytics_visitor", type_="foreignkey")
        for column in ("visitor_id", "actor_kind", "device_category", "role_category", "duration_seconds", "error_category"):
            batch.drop_column(column)
    with op.batch_alter_table("interviews") as batch:
        batch.drop_constraint("fk_interviews_analytics_visitor", type_="foreignkey")
        for column in ("question_limit", "analytics_visitor_id", "analytics_device", "analytics_role", "analytics_actor"):
            batch.drop_column(column)
    op.drop_table("analytics_visitors")
    with op.batch_alter_table("users") as batch:
        batch.alter_column("email", existing_type=sa.String(320), nullable=False)
        batch.alter_column("password_hash", existing_type=sa.String(255), nullable=False)
        batch.drop_column("is_guest")
        batch.drop_column("registered_at")
        batch.drop_column("guest_created_at")
