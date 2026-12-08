"""Add server-side sessions, account action tokens, and authentication security state."""

import sqlalchemy as sa
from alembic import op


revision = "auth_security_sessions"
down_revision = "add_user_target_role"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("legacy_email_access", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute(sa.text("UPDATE users SET legacy_email_access = true WHERE email_verified = false"))
    op.add_column("users", sa.Column("totp_secret", sa.String(255)))
    op.add_column("users", sa.Column("totp_pending_secret", sa.String(255)))
    op.add_column("users", sa.Column("totp_pending_expires_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("totp_last_counter", sa.BigInteger()))

    op.add_column("sessions", sa.Column("token_digest", sa.String(64)))
    op.add_column("sessions", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.add_column("sessions", sa.Column("mfa_verified_at", sa.DateTime(timezone=True)))
    op.create_index("ix_sessions_token_digest", "sessions", ["token_digest"], unique=True)
    op.execute(sa.text("UPDATE sessions SET ended_at = CURRENT_TIMESTAMP WHERE ended_at IS NULL"))

    op.create_table(
        "auth_action_tokens",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_auth_action_tokens_user_id", "auth_action_tokens", ["user_id"])
    op.create_index("ix_auth_action_tokens_expires_at", "auth_action_tokens", ["expires_at"])
    op.create_table(
        "auth_rate_limits",
        sa.Column("bucket", sa.String(64), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_rate_limits_expires_at", "auth_rate_limits", ["expires_at"])


def downgrade():
    op.drop_table("auth_rate_limits")
    op.drop_table("auth_action_tokens")
    op.drop_index("ix_sessions_token_digest", table_name="sessions")
    for column in ("mfa_verified_at", "expires_at", "token_digest"):
        op.drop_column("sessions", column)
    for column in ("totp_last_counter", "totp_pending_expires_at", "totp_pending_secret", "totp_secret", "legacy_email_access"):
        op.drop_column("users", column)
