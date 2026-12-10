"""Save the selected interviewer voice on each interview."""

import sqlalchemy as sa
from alembic import op


revision = "add_interviewer_voice"
down_revision = "auth_security_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("interviews", sa.Column("interviewer_voice", sa.String(30), nullable=True))


def downgrade():
    op.drop_column("interviews", "interviewer_voice")
