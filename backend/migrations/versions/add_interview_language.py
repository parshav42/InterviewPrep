"""Store the spoken language for each interview."""

import sqlalchemy as sa
from alembic import op


revision = "add_interview_language"
down_revision = "add_interviewer_voice"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("interviews", sa.Column("language", sa.String(2), nullable=False, server_default="en"))


def downgrade():
    op.drop_column("interviews", "language")
