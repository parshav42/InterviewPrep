from dataclasses import dataclass
from datetime import timedelta
import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import as_utc, keyed_digest, random_token, token_digest, utcnow
from app.db.models.user import User, UserSession

READ_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class AuthenticatedSession:
    user: User
    session: UserSession
    csrf_token: str


def session_cookie_name() -> str:
    return "__Host-interviewai_session" if get_settings().secure_auth_cookies else "interviewai_session"


def validate_origin(request: Request) -> None:
    settings = get_settings()
    origin = request.headers.get("origin")
    if origin is None:
        try:
            referer = urlsplit(request.headers.get("referer", ""))
        except ValueError as error:
            raise HTTPException(403, "Request origin is not allowed") from error
        if referer.netloc:
            origin = f"{referer.scheme}://{referer.netloc}"
        elif request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Request origin is not allowed")
    if origin is not None:
        public_url = urlsplit(settings.auth_public_url)
        allowed = {*settings.cors_origins, f"{request.url.scheme}://{request.url.netloc}"}
        if public_url.netloc:
            allowed.add(f"{public_url.scheme}://{public_url.netloc}")
        if origin == "null" or origin not in allowed:
            raise HTTPException(403, "Request origin is not allowed")


def needs_email_verification(user: User) -> bool:
    settings = get_settings()
    return not user.is_guest and not user.email_verified and (
        settings.enforce_email_otp or (settings.auth_require_verified_email and (
            settings.auth_require_existing_email_verification or not user.legacy_email_access
        ))
    )


def read_session(request: Request, db: Session, *, enforce_email: bool = True) -> AuthenticatedSession:
    token = request.cookies.get(session_cookie_name(), "")
    if len(token) != 43:
        raise HTTPException(401, "Sign in to continue")
    now = utcnow()
    row = db.execute(
        select(User, UserSession)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_digest == token_digest(token),
            UserSession.ended_at.is_(None),
            UserSession.expires_at > now,
            User.is_active.is_(True),
        )
    ).one_or_none()
    if not row:
        raise HTTPException(401, "Sign in to continue")
    user, session = row
    if user.totp_enabled and session.mfa_verified_at is None:
        raise HTTPException(401, "Sign in to continue")
    csrf_token = keyed_digest("csrf-session", token)
    if request.method not in READ_METHODS:
        validate_origin(request)
        supplied = request.headers.get("x-csrf-token", "")
        if not hmac.compare_digest(supplied.encode(), csrf_token.encode()):
            raise HTTPException(403, "CSRF validation failed")
    if enforce_email and needs_email_verification(user):
        raise HTTPException(403, "Verify your email to continue")
    return AuthenticatedSession(user, session, csrf_token)


def start_session(user: User, response: Response, db: Session, *, mfa_verified: bool = False) -> AuthenticatedSession:
    settings = get_settings()
    token = random_token()
    now = utcnow()
    age = settings.guest_session_days * 86400 if user.is_guest else settings.auth_session_ttl_minutes * 60
    user.last_login_at = now
    session = UserSession(
        user_id=user.id,
        token_digest=token_digest(token),
        expires_at=now + timedelta(seconds=age),
        mfa_verified_at=now if mfa_verified else None,
    )
    db.add(session)
    db.commit()
    response.set_cookie(
        session_cookie_name(), token, max_age=age, secure=settings.secure_auth_cookies,
        httponly=True, samesite=settings.auth_cookie_samesite, path="/",
    )
    return AuthenticatedSession(user, session, keyed_digest("csrf-session", token))


def clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        session_cookie_name(), secure=settings.secure_auth_cookies,
        httponly=True, samesite=settings.auth_cookie_samesite, path="/",
    )


def end_session(session: UserSession) -> None:
    session.ended_at = utcnow()
    session.session_duration_seconds = max(0, int((session.ended_at - as_utc(session.started_at)).total_seconds()))


def revoke_user_sessions(db: Session, user: User) -> None:
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.ended_at.is_(None)).values(ended_at=utcnow()))
