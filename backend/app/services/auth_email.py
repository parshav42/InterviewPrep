from datetime import timedelta
from email.utils import parseaddr
import logging

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import random_token, token_digest, utcnow
from app.db.database import SessionLocal
from app.db.models.user import AuthActionToken, User
from app.services.email_verification import CODE_SECONDS

logger = logging.getLogger(__name__)
VERIFY = "verify-email"
RESET = "reset-password"


def send_auth_email(email: str, subject: str, text: str, html: str | None = None) -> None:
    settings = get_settings()
    with httpx.Client(timeout=10) as client:
        if settings.email_otp_enabled:
            name, address = parseaddr(settings.auth_email_from)
            response = client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": settings.brevo_api_key.get_secret_value()},
                json={
                    "sender": {"name": name or "InterviewAI", "email": address},
                    "to": [{"email": email}], "subject": subject, "textContent": text,
                    **({"htmlContent": html} if html else {}),
                },
            )
        else:
            response = client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"},
                json={"from": settings.auth_email_from, "to": [email], "subject": subject, "text": text},
            )
        response.raise_for_status()


def deliver_email(email: str, subject: str, message: str, kind: str, html: str | None = None) -> None:
    try:
        send_auth_email(email, subject, message, html)
    except httpx.HTTPStatusError as error:
        logger.warning("Auth email delivery failed for %s (HTTP %s)", kind, error.response.status_code)
    except httpx.HTTPError as error:
        logger.warning("Auth email delivery failed for %s (%s)", kind, type(error).__name__)


def deliver_verification_code(email: str, code: str) -> None:
    if not get_settings().email_otp_enabled:
        return
    minutes = CODE_SECONDS // 60
    subject = "Your InterviewAI verification code"
    text = (f"Your verification code is {code}. It expires in {minutes} minutes.\n\n"
            "Enter this code on InterviewAI to verify your email.\n\n"
            "If you did not request this email, you can ignore it.")
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;background:#f7f7fc;color:#201933;font-family:Arial,sans-serif">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f7f7fc">
    <tr><td align="center" style="padding:24px 12px">
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:520px;background:#fff;border:1px solid #e8e3f1;border-radius:16px">
        <tr><td style="background:#211739;color:#fff;padding:22px 24px;border-radius:15px 15px 0 0;font-size:20px;font-weight:bold">InterviewAI</td></tr>
        <tr><td style="padding:28px 24px">
          <h1 style="margin:0 0 12px;font-size:24px;line-height:1.25">Verify your email</h1>
          <p style="margin:0 0 20px;line-height:1.55">Enter this code on InterviewAI to finish verifying your email.</p>
          <p style="margin:0 0 18px;padding:16px;background:#f1ebff;border-radius:10px;color:#4e29b8;font-size:30px;font-weight:bold;letter-spacing:0.2em;text-align:center">{code}</p>
          <p style="margin:0;color:#665f77;line-height:1.55">This code expires in {minutes} minutes. If you did not request this email, you can ignore it.</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""
    deliver_email(email, subject, text, "email verification", html)


def deliver_password_reset(email: str) -> None:
    settings = get_settings()
    if settings.auth_email_provider == "disabled":
        return
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)).with_for_update())
        if not user or not user.email_verified:
            return
        now = utcnow()
        token = random_token()
        db.execute(delete(AuthActionToken).where(AuthActionToken.expires_at <= now))
        db.add(AuthActionToken(
            token_digest=token_digest(token), user_id=user.id, purpose=RESET,
            expires_at=now + timedelta(minutes=30),
        ))
        db.commit()
    link = f"{settings.auth_public_url.rstrip('/')}/#{RESET}={token}"
    deliver_email(email, "Reset your InterviewAI password",
                  f"Choose a new password using this one-time link:\n\n{link}\n\n"
                  "If you did not request this, you can ignore this email.", RESET)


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
