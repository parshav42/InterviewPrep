"""Save the target role on the user's profile."""

import sqlalchemy as sa
from alembic import op


revision = "add_user_target_role"
down_revision = "restore_five_free_credits"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("target_role", sa.String(180), nullable=True))
    op.execute("""
        UPDATE users SET target_role = (
            SELECT jobs.title FROM jobs
            WHERE jobs.user_id = users.id AND TRIM(jobs.title) <> ''
            ORDER BY jobs.created_at DESC, jobs.id DESC LIMIT 1
        )
    """)


def downgrade():
    op.drop_column("users", "target_role")
