"""restore five free interview credits"""
from alembic import op

revision = "restore_five_free_credits"
down_revision = "2c0d4b97c9a5"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE credits SET balance_minutes = 5")


def downgrade():
    op.execute("UPDATE credits SET balance_minutes = 1")
