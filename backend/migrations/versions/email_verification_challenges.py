"""Add a single current email verification challenge per account."""

from alembic import op
import sqlalchemy as sa

revision = "email_verification_challenges"
down_revision = "guest_product_analytics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_verification_challenges",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("nonce", sa.Uuid(), nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_email", sa.String(320), unique=True),
        sa.Column("pending_password_hash", sa.String(255)),
        sa.Column("pending_full_name", sa.String(160)),
        sa.Column("pending_until", sa.DateTime(timezone=True)),
        sa.CheckConstraint("attempts >= 0 AND attempts <= 5", name="email_otp_attempts_range"),
    )


def downgrade() -> None:
    op.drop_table("email_verification_challenges")
