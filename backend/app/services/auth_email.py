from datetime import timedelta
import logging
from secrets import randbelow
from uuid import UUID

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import keyed_digest, random_token, token_digest, utcnow
from app.db.database import SessionLocal
from app.db.models.user import AuthActionToken, User

logger = logging.getLogger(__name__)
VERIFY = "verify-email"
VERIFY_CODE = "verify-email-code"
VERIFY_PROOF = "verify-email-proof"
RESET = "reset-password"
CODE_MINUTES = 10


def verification_code_digest(user_id: UUID, code: str) -> str:
    return keyed_digest(VERIFY_CODE, f"{user_id}:{code}")


def new_verification_proof(db: Session, user_id: UUID | None) -> str:
    token = random_token()
    # Return the same response shape for duplicate signups without authorizing them.
    if user_id is not None:
        db.add(AuthActionToken(token_digest=token_digest(token), user_id=user_id,
                               purpose=VERIFY_PROOF, expires_at=utcnow() + timedelta(minutes=30)))
    return token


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
        if not user or (purpose == VERIFY_CODE and user.email_verified) or (purpose == RESET and not user.email_verified):
            return
        now = utcnow()
        if purpose == VERIFY_CODE:
            db.execute(update(AuthActionToken).where(
                AuthActionToken.user_id == user.id, AuthActionToken.purpose == VERIFY_CODE,
                AuthActionToken.consumed_at.is_(None), AuthActionToken.expires_at > now,
            ).values(consumed_at=now))
            prior_codes = select(AuthActionToken.token_digest).where(
                AuthActionToken.user_id == user.id, AuthActionToken.purpose == VERIFY_CODE,
            )
            prior_digests = set(db.scalars(prior_codes))
            code = f"{randbelow(1_000_000):06d}"
            digest = verification_code_digest(user.id, code)
            while digest in prior_digests:
                code = f"{randbelow(1_000_000):06d}"
                digest = verification_code_digest(user.id, code)
            expires = now + timedelta(minutes=CODE_MINUTES)
            subject = "Your InterviewAI verification code"
            message = f"Your verification code is {code}. It expires in {CODE_MINUTES} minutes.\n\nEnter it in InterviewAI to verify your email."
        else:
            token = random_token()
            digest = token_digest(token)
            expires = now + timedelta(minutes=30)
            subject = "Reset your InterviewAI password"
            link = f"{settings.auth_public_url.rstrip('/')}/#{RESET}={token}"
            message = f"Choose a new password using this one-time link:\n\n{link}"
        db.execute(delete(AuthActionToken).where(AuthActionToken.expires_at <= now))
        db.add(AuthActionToken(token_digest=digest, user_id=user.id, purpose=purpose, expires_at=expires))
        db.commit()
    try:
        send_auth_email(email, subject, f"{message}\n\nIf you did not request this, you can ignore this email.")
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
