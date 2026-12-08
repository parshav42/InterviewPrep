from datetime import timedelta
import logging

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import random_token, token_digest, utcnow
from app.db.database import SessionLocal
from app.db.models.user import AuthActionToken, User

logger = logging.getLogger(__name__)
VERIFY = "verify-email"
RESET = "reset-password"
TOKEN_LIFETIMES = {VERIFY: timedelta(hours=24), RESET: timedelta(minutes=30)}


def send_auth_email(email: str, subject: str, text: str) -> None:
    settings = get_settings()
    with httpx.Client(timeout=10) as client:
        response = client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"},
            json={"from": settings.auth_email_from, "to": [email], "subject": subject, "text": text},
        )
        response.raise_for_status()


def deliver_action_email(email: str, purpose: str) -> None:
    settings = get_settings()
    if settings.auth_email_provider == "disabled":
        return
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)).with_for_update())
        if not user or (purpose == VERIFY and user.email_verified) or (purpose == RESET and not user.email_verified):
            return
        now = utcnow()
        token = random_token()
        db.execute(delete(AuthActionToken).where(AuthActionToken.expires_at <= now))
        db.add(AuthActionToken(
            token_digest=token_digest(token), user_id=user.id,
            purpose=purpose, expires_at=now + TOKEN_LIFETIMES[purpose],
        ))
        db.commit()
    link = f"{settings.auth_public_url.rstrip('/')}/#{purpose}={token}"
    subject, lead = (
        ("Verify your InterviewAI email", "Confirm your email address")
        if purpose == VERIFY else ("Reset your InterviewAI password", "Choose a new password")
    )
    try:
        send_auth_email(email, subject, f"{lead} using this one-time link:\n\n{link}\n\nIf you did not request this, you can ignore this email.")
    except httpx.HTTPStatusError as error:
        logger.warning("Auth email delivery failed for %s (HTTP %s)", purpose, error.response.status_code)
    except httpx.HTTPError as error:
        logger.warning("Auth email delivery failed for %s (%s)", purpose, type(error).__name__)


def active_token_user(db: Session, token: str, purpose: str) -> User | None:
    # Serialize confirmation and reset per account, then reread the token after taking the lock.
    digest = token_digest(token)
    active = select(AuthActionToken).where(
        AuthActionToken.token_digest == digest, AuthActionToken.purpose == purpose,
        AuthActionToken.consumed_at.is_(None),
    )
    owner = db.scalar(active.with_only_columns(AuthActionToken.user_id).where(AuthActionToken.expires_at > utcnow()))
    if not owner:
        return None
    user = db.scalar(select(User).where(User.id == owner, User.is_active.is_(True)).with_for_update())
    if user and db.scalar(active.with_only_columns(AuthActionToken.token_digest).where(AuthActionToken.expires_at > utcnow())):
        return user
    return None
