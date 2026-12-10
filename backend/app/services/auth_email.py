from datetime import date, timedelta
from email.utils import parseaddr
from html import escape
import logging
import re

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import random_token, token_digest, utcnow
from app.db.database import SessionLocal
from app.db.models.user import AuthActionToken, EmailVerificationChallenge, User
from app.services.email_verification import CODE_SECONDS

logger = logging.getLogger("uvicorn.error.auth_email")
VERIFY = "verify-email"
RESET = "reset-password"


def check_brevo_configuration(settings: Settings) -> bool:
    issues = settings.brevo_configuration_issues()
    if issues:
        logger.warning("Brevo email unavailable: missing or invalid settings=%s", ",".join(issues))
    return not issues


def brevo_error_reason(response: httpx.Response) -> str:
    status = response.status_code
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "provider_unavailable"
    try:
        payload = response.json()
    except ValueError:
        payload = None
    # Classify the upstream error without logging arbitrary response fields or message text.
    message = payload.get("message") if isinstance(payload, dict) else None
    code = payload.get("code") if isinstance(payload, dict) else None
    message = message.casefold() if isinstance(message, str) else ""
    if code == "ip_not_authorized" or (re.search(r"\bip\b", message) and any(
        word in message for word in ("authorized", "authorised", "allowlist", "whitelist", "blocked", "unrecognized", "unrecognised")
    )):
        return "ip_authorization"
    if code in ("sender_not_verified", "invalid_sender") or (
        ("sender" in message or "from address" in message) and any(
            word in message for word in ("verified", "authenticated", "invalid", "not valid", "not allowed", "not authorized")
        )
    ):
        return "sender_verification"
    if status in (401, 403):
        return "api_key_or_ip_authorization"
    return "provider_rejected"


def send_auth_email(email: str, subject: str, text: str, html: str | None = None) -> int:
    settings = get_settings()
    with httpx.Client(timeout=10) as client:
        if settings.email_otp_enabled:
            _, address = parseaddr(settings.auth_email_from)
            response = client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": settings.brevo_api_key.get_secret_value().strip()},
                json={
                    "sender": {"name": "InterviewAI", "email": address},
                    "to": [{"email": email}], "subject": subject,
                    **({"htmlContent": html, "textContent": text} if html else {"textContent": text}),
                },
            )
        else:
            response = client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"},
                json={"from": settings.auth_email_from, "to": [email], "subject": subject, "text": text},
            )
        response.raise_for_status()
        return response.status_code


def deliver_email(email: str, subject: str, message: str, kind: str, html: str | None = None) -> None:
    provider = get_settings().auth_email_provider
    try:
        status = send_auth_email(email, subject, message, html)
    except httpx.HTTPStatusError as error:
        reason = brevo_error_reason(error.response) if provider == "brevo" else "provider_rejected"
        logger.warning("Auth email delivery failed: provider=%s operation=%s status=%d reason=%s",
                       provider, kind, error.response.status_code, reason)
    except httpx.HTTPError as error:
        logger.warning("Auth email delivery failed: provider=%s operation=%s reason=network_error error_class=%s",
                       provider, kind, type(error).__name__)
    else:
        logger.info("Auth email accepted: provider=%s operation=%s status=%s", provider, kind, status)


def deliver_verification_code(email: str, code: str) -> None:
    settings = get_settings()
    if not check_brevo_configuration(settings):
        return
    with SessionLocal() as db:
        name = db.scalar(select(User.full_name).where(User.email == email.lower()))
        if name is None:
            name = db.scalar(select(EmailVerificationChallenge.pending_full_name).where(
                EmailVerificationChallenge.pending_email == email.lower(),
            ))
    greeting_name = " ".join(name.split()) if name and name.strip() else "there"
    safe_name = escape(greeting_name)
    safe_code = escape(code)
    minutes, seconds = divmod(CODE_SECONDS, 60)
    expiry_parts = []
    if minutes:
        expiry_parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if seconds:
        expiry_parts.append(f"{seconds} second{'s' if seconds != 1 else ''}")
    expiry = " and ".join(expiry_parts) or "0 seconds"
    year = date.today().year
    subject = "Verify your InterviewAI account"
    text = (
        f"Hello, {greeting_name}.\n\n"
        "Verify your InterviewAI account using this code:\n\n"
        f"{code}\n\n"
        f"This code expires in {expiry}.\n\n"
        "Security reminder: Never share this code with anyone. InterviewAI will never ask you to share it.\n\n"
        "If you did not request account registration, you can ignore this email. No account will be verified unless this code is entered.\n\n"
        f"© {year} InterviewAI. All rights reserved."
    )
    logo_origin = settings.auth_public_origin or settings.auth_public_url.rstrip("/")
    logo_url = f"{logo_origin}/css/artwork/logo-dark.svg"
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    @media only screen and (max-width: 620px) {{
      .email-gutter {{ padding: 20px 10px !important; }}
      .email-content {{ padding: 30px 22px !important; }}
      .email-code {{ font-size: 32px !important; letter-spacing: 7px !important; }}
    }}
  </style>
</head>
<body style="margin:0;padding:0;background-color:#171126;color:#201933;font-family:Arial,Helvetica,sans-serif">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">
    Your InterviewAI account verification code is {safe_code}. It expires in {escape(expiry)}.
  </div>
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" bgcolor="#171126" style="width:100%;background-color:#171126">
    <tr><td align="center" class="email-gutter" style="padding:40px 16px">
      <table role="presentation" width="600" cellspacing="0" cellpadding="0" border="0" style="width:100%;max-width:600px;background-color:#ffffff;border:1px solid #e8e3f1;border-radius:18px">
        <tr><td bgcolor="#201933" style="padding:26px 32px;background-color:#201933;border-radius:18px 18px 0 0">
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
            <tr><td align="left">
              <img src="{logo_url}" width="156" height="35" alt="InterviewAI" style="display:block;width:156px;height:auto;max-width:100%;border:0;color:#ffffff;font-family:Arial,Helvetica,sans-serif;font-size:18px;font-weight:bold">
            </td></tr>
          </table>
        </td></tr>
        <tr><td class="email-content" style="padding:40px 42px 32px">
          <p style="margin:0 0 10px;color:#6238d8;font-size:12px;font-weight:bold;letter-spacing:1.5px;text-transform:uppercase">Account verification</p>
          <h1 style="margin:0 0 18px;color:#201933;font-size:28px;line-height:1.25;font-weight:700">Verify your account</h1>
          <p style="margin:0 0 14px;color:#201933;font-size:16px;line-height:1.6">Hello, {safe_name}.</p>
          <p style="margin:0 0 26px;color:#665f77;font-size:15px;line-height:1.65">Use the one-time verification code below to finish setting up your InterviewAI account.</p>
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
            <tr><td align="center" bgcolor="#6238d8" style="padding:22px 12px;background-color:#6238d8;border-radius:12px">
              <p style="margin:0 0 8px;color:#e5dcff;font-size:11px;font-weight:bold;letter-spacing:1.8px">YOUR VERIFICATION CODE</p>
              <p class="email-code" style="margin:0;color:#ffffff;font-size:38px;line-height:1.25;font-weight:bold;letter-spacing:10px;font-family:Arial,Helvetica,sans-serif">{safe_code}</p>
            </td></tr>
          </table>
          <p style="margin:20px 0 22px;color:#665f77;font-size:14px;line-height:1.6;text-align:center">This code expires in <strong style="color:#201933">{escape(expiry)}</strong>.</p>
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">
            <tr><td bgcolor="#f1ebff" style="padding:16px 18px;background-color:#f1ebff;border-radius:10px">
              <p style="margin:0 0 5px;color:#201933;font-size:14px;line-height:1.5;font-weight:bold">Keep your code private</p>
              <p style="margin:0;color:#4b425c;font-size:13px;line-height:1.6">For your security, never share this code with anyone. InterviewAI will never ask you to share it.</p>
            </td></tr>
          </table>
          <p style="margin:22px 0 0;color:#665f77;font-size:13px;line-height:1.65">If you did not request account registration, you can safely ignore this email. No account will be verified unless this code is entered.</p>
        </td></tr>
        <tr><td style="padding:0 42px"><div style="height:1px;background-color:#e8e3f1;line-height:1px">&nbsp;</div></td></tr>
        <tr><td align="center" style="padding:20px 24px 24px;color:#817a90;font-size:12px;line-height:1.6">
          &copy; {year} InterviewAI. All rights reserved.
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
    if settings.email_otp_enabled and not check_brevo_configuration(settings):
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
