from math import ceil
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.api.dependencies import current_session
from app.core.auth_rate_limit import EMAIL_RESEND_SECONDS, limit_auth_attempt, limit_guest_signup, reserve_email_verification_send
from app.core.config import get_settings
from app.core.security import DUMMY_PASSWORD_HASH, as_utc, hash_password, token_digest, utcnow, verify_password
from app.core.sessions import (
    AuthenticatedSession, clear_session_cookie, end_session, needs_email_verification, read_session,
    revoke_user_sessions, start_session, validate_origin,
)
from app.db.database import get_db
from app.db.models.domain import CreditTransaction
from app.db.models.user import AuthActionToken, EmailVerificationChallenge, User, UserRole
from app.schemas.auth import (
    AuthResponse, EmailRequest, EmailVerificationTiming, EmailVerifiedResponse, GuestConversionResponse,
    LoginRequest, MFAConfirmRequest, MFADisableRequest, PasswordResetRequest, ReauthenticateRequest,
    RegisterRequest, RegistrationResponse, VerifyEmailCodeRequest, VerifyEmailRequest,
)
from app.services.auth_email import (
    RESET, VERIFY, active_token_user, check_brevo_configuration, deliver_password_reset, deliver_verification_code,
)
from app.services.auth_mfa import begin_enrollment, confirm_enrollment, consume_code
from app.services.credit_service import INITIAL_CREDIT_INTERVIEWS, ensure_credit_account, grant_interviews
from app.services.email_verification import (
    CODE_SECONDS, VERIFY_PROOF, check_verification_code, find_verification_user, issue_verification_code,
    new_verification_proof, stage_guest_conversion,
)
from app.services.product_analytics import emit_event

router = APIRouter(prefix="/api/auth", tags=["auth"])
Database = Annotated[Session, Depends(get_db)]
CurrentSession = Annotated[AuthenticatedSession, Depends(current_session)]
PublicAuthOrigin = Depends(validate_origin)

LOGIN_ERROR = "Invalid email, password, or code"
REGISTER_MESSAGE = "If this address can be registered, you can sign in after any required email verification."
EMAIL_TIMING = EmailVerificationTiming(expires_in=CODE_SECONDS, resend_in=EMAIL_RESEND_SECONDS)


def email_otp_available() -> bool:
    settings = get_settings()
    if not settings.enforce_email_otp:
        return False
    if not check_brevo_configuration(settings):
        raise HTTPException(503, "Email verification is temporarily unavailable. Try again later.")
    return True


def session_response(auth: AuthenticatedSession) -> AuthResponse:
    settings = get_settings()
    return AuthResponse(
        user=auth.user, csrf_token=auth.csrf_token,
        mfa_available=bool(settings.auth_totp_encryption_key),
        admin_mfa_required=settings.auth_require_admin_mfa and auth.user.role == UserRole.ADMIN,
        **({"verification_required": True} if needs_email_verification(auth.user) else {}),
        **({"guest_max_interview_minutes": settings.guest_max_interview_minutes} if auth.user.is_guest else {}),
    )


@router.post("/register", status_code=201, response_model=RegistrationResponse, response_model_exclude_none=True, dependencies=[PublicAuthOrigin])
def register(payload: RegisterRequest, request: Request, background_tasks: BackgroundTasks, db: Database) -> RegistrationResponse:
    otp_enabled = email_otp_available()
    email = payload.email.lower()
    limit_auth_attempt(db, request, "register", email)
    retry_after = 0
    existing = None
    if otp_enabled:
        # Keep the same cooldown-before-user lock order as resend.
        retry_after = reserve_email_verification_send(db, email, reject_on_cooldown=False)
        existing = db.scalar(select(User).where(User.email == email).with_for_update())

    proof_user_id = None
    if existing:
        valid_password = verify_password(payload.password, existing.password_hash or DUMMY_PASSWORD_HASH)
        if valid_password and existing.is_active and not existing.is_guest and not existing.email_verified:
            proof_user_id = existing.id
    else:
        insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
        user_id = db.scalar(
            insert(User)
            .values(email=email, password_hash=hash_password(payload.password), full_name=payload.full_name.strip(),
                    registered_at=utcnow(), email_verified=False)
            .on_conflict_do_nothing(index_elements=[User.email])
            .returning(User.id)
        )
        if user_id:
            ensure_credit_account(db, user_id)
            emit_event(db, "user_registered", request=request, user=db.get(User, user_id))
            proof_user_id = user_id
            if otp_enabled and retry_after:
                reserve_email_verification_send(db, email, restart=True)
                retry_after = 0

    result = RegistrationResponse(message=REGISTER_MESSAGE)
    if otp_enabled:
        result.email_verification_token = new_verification_proof(db, proof_user_id)
        result.verification = EMAIL_TIMING
        if proof_user_id and not retry_after:
            background_tasks.add_task(deliver_verification_code, email, issue_verification_code(db, proof_user_id))
        elif proof_user_id:
            challenge = db.get(EmailVerificationChallenge, proof_user_id)
            remaining = (as_utc(challenge.expires_at) - utcnow()).total_seconds() if challenge else 0
            result.verification = EmailVerificationTiming(expires_in=max(0, ceil(remaining)), resend_in=retry_after)
    db.commit()
    return result


@router.post("/guest", status_code=201, response_model=AuthResponse, response_model_exclude_unset=True, dependencies=[PublicAuthOrigin])
def create_guest(request: Request, response: Response, db: Database) -> AuthResponse:
    try:
        existing = read_session(request, db, enforce_email=False)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
    else:
        return session_response(existing)
    limit_guest_signup(db, request)
    guest = User(full_name="Guest", is_guest=True, guest_created_at=utcnow())
    db.add(guest)
    db.flush()
    ensure_credit_account(db, guest.id, allocation=get_settings().guest_free_interviews)
    emit_event(db, "guest_session_created", request=request, user=guest)
    return session_response(start_session(guest, response, db))


@router.post("/guest/convert", response_model=GuestConversionResponse, response_model_exclude_unset=True)
def convert_guest(
    payload: RegisterRequest, request: Request, response: Response, background_tasks: BackgroundTasks,
    auth: CurrentSession, db: Database,
) -> AuthResponse | GuestConversionResponse:
    if not auth.user.is_guest:
        raise HTTPException(409, "This session already has an account.")
    email = payload.email.lower()
    otp_enabled = email_otp_available()
    limit_auth_attempt(db, request, "register", email)
    password_hash = hash_password(payload.password)
    if otp_enabled:
        reserve_email_verification_send(db, email, restart=True)
        code = stage_guest_conversion(db, auth.user.id, email, password_hash, payload.full_name)
        proof = new_verification_proof(db, auth.user.id if code is not None else None)
        db.commit()
        if code is not None:
            background_tasks.add_task(deliver_verification_code, email, code)
        return GuestConversionResponse(
            user=auth.user, verification_required=True, email_verification_token=proof, verification=EMAIL_TIMING,
            mfa_available=bool(get_settings().auth_totp_encryption_key), admin_mfa_required=False,
        )
    try:
        changed = db.execute(update(User).where(User.id == auth.user.id, User.is_guest.is_(True)).values(
            email=email, password_hash=password_hash, full_name=payload.full_name, is_guest=False, registered_at=utcnow(),
        ))
        if not changed.rowcount:
            raise HTTPException(409, "This session already has an account.")
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account already uses this email address.")
    user = auth.user
    db.refresh(user)
    complete_guest_conversion(db, request, user)
    return session_response(start_session(user, response, db))


def complete_guest_conversion(db: Session, request: Request, user: User) -> None:
    allocation = db.scalar(select(func.sum(CreditTransaction.amount_minutes)).where(
        CreditTransaction.user_id == user.id, CreditTransaction.transaction_type == "GRANT",
    )) or 0
    if allocation < INITIAL_CREDIT_INTERVIEWS:
        grant_interviews(db, user.id, INITIAL_CREDIT_INTERVIEWS - allocation, "guest_conversion", tx_type="GRANT")
    revoke_user_sessions(db, user)
    emit_event(db, "user_registered", request=request, user=user, metadata={"converted_guest": True})


@router.post("/login", response_model=AuthResponse, response_model_exclude_unset=True, dependencies=[PublicAuthOrigin])
def login(payload: LoginRequest, request: Request, response: Response, db: Database) -> AuthResponse:
    email = payload.email.lower()
    limit_auth_attempt(db, request, "login", email)
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    valid_password = verify_password(payload.password, (user.password_hash if user else None) or DUMMY_PASSWORD_HASH)
    if not valid_password or not user or not user.is_active:
        raise HTTPException(401, LOGIN_ERROR)
    if needs_email_verification(user):
        raise HTTPException(403, "Verify your email to continue")
    if user.totp_enabled:
        if not payload.code:
            raise HTTPException(403, "Enter your authenticator code")
        if not consume_code(db, user, payload.code):
            raise HTTPException(401, LOGIN_ERROR)
    return session_response(start_session(user, response, db, mfa_verified=user.totp_enabled))


@router.get("/session", response_model=AuthResponse, response_model_exclude_unset=True)
def session(auth: CurrentSession) -> AuthResponse:
    return session_response(auth)


@router.post("/logout", status_code=204, dependencies=[PublicAuthOrigin])
def logout(request: Request, response: Response, db: Database) -> None:
    try:
        auth = read_session(request, db, enforce_email=False)
    except HTTPException as error:
        if error.status_code != 401:
            raise
    else:
        end_session(auth.session)
        db.commit()
    clear_session_cookie(response)


@router.post("/resend-verification", status_code=202, response_model=RegistrationResponse, response_model_exclude_none=True, dependencies=[PublicAuthOrigin])
def resend_verification(payload: EmailRequest, request: Request, background_tasks: BackgroundTasks, db: Database) -> RegistrationResponse:
    otp_enabled = email_otp_available()
    email = payload.email.lower()
    limit_auth_attempt(db, request, "resend", email)
    result = RegistrationResponse(message="If verification is available for this address, you’ll receive a new code.")
    if otp_enabled:
        reserve_email_verification_send(db, email)
        user = find_verification_user(db, email)
        if user:
            background_tasks.add_task(deliver_verification_code, email, issue_verification_code(db, user.id))
        db.commit()
        result.verification = EMAIL_TIMING
    return result


@router.post("/forgot-password", status_code=202, dependencies=[PublicAuthOrigin])
def forgot_password(payload: EmailRequest, request: Request, background_tasks: BackgroundTasks, db: Database) -> dict[str, str]:
    email = payload.email.lower()
    limit_auth_attempt(db, request, "forgot", email)
    background_tasks.add_task(deliver_password_reset, email)
    return {"message": "If password reset is available for this address, you’ll receive an email."}


def consume_action_token(db: Session, token: str, purpose: str) -> User:
    user = active_token_user(db, token, purpose)
    now = utcnow()
    if not user or not db.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.token_digest == token_digest(token), AuthActionToken.purpose == purpose,
            AuthActionToken.consumed_at.is_(None), AuthActionToken.expires_at > now,
        )
        .values(consumed_at=now)
    ).rowcount:
        raise HTTPException(400, "This link is invalid or expired. Request a new one.")
    db.execute(
        update(AuthActionToken)
        .where(AuthActionToken.user_id == user.id, AuthActionToken.purpose == purpose, AuthActionToken.consumed_at.is_(None))
        .values(consumed_at=now)
    )
    return user


@router.post("/verify-email", dependencies=[PublicAuthOrigin])
def verify_email(payload: VerifyEmailRequest, request: Request, db: Database) -> dict[str, str]:
    limit_auth_attempt(db, request, "verify", payload.token)
    user = consume_action_token(db, payload.token, VERIFY)
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(400, "This link or password is invalid.")
    user.email_verified = True
    db.commit()
    return {"status": "verified"}


@router.post("/verify-email-code", response_model=EmailVerifiedResponse, response_model_exclude_unset=True, dependencies=[PublicAuthOrigin])
def verify_email_code(payload: VerifyEmailCodeRequest, request: Request, response: Response, db: Database) -> EmailVerifiedResponse:
    email = payload.email.lower()
    limit_auth_attempt(db, request, "verify", email)
    invalid = HTTPException(400, {"code": "invalid_email_code", "message": "Invalid code or account details. Check them or request a new code."})
    user = find_verification_user(db, email)
    now = utcnow()
    pending = db.get(EmailVerificationChallenge, user.id) if user and user.is_guest else None
    if payload.verification_token and user:
        valid_account = db.scalar(select(AuthActionToken.token_digest).where(
            AuthActionToken.token_digest == token_digest(payload.verification_token),
            AuthActionToken.user_id == user.id, AuthActionToken.purpose == VERIFY_PROOF,
            AuthActionToken.consumed_at.is_(None), AuthActionToken.expires_at > now,
        )) is not None
    else:
        password_hash = pending.pending_password_hash if pending else (user.password_hash if user else None)
        valid_account = bool(payload.password and verify_password(payload.password, password_hash or DUMMY_PASSWORD_HASH))
    if not user or not valid_account:
        raise invalid
    outcome = check_verification_code(db, user.id, payload.code)
    if outcome == "expired":
        raise HTTPException(400, {"code": "expired_email_code", "message": "This code expired. Request a new code."})
    if outcome == "locked":
        raise HTTPException(400, {"code": "locked_email_code", "message": "This code has reached the attempt limit. Request a new code."})
    if outcome != "verified":
        raise invalid
    db.execute(update(AuthActionToken).where(
        AuthActionToken.user_id == user.id, AuthActionToken.purpose.in_((VERIFY, VERIFY_PROOF)),
        AuthActionToken.consumed_at.is_(None), AuthActionToken.expires_at > now,
    ).values(consumed_at=now))
    user.email_verified = True
    if pending:
        user.email = email
        user.password_hash = pending.pending_password_hash
        user.full_name = pending.pending_full_name
        user.is_guest = False
        user.registered_at = now
        pending.pending_email = pending.pending_password_hash = pending.pending_full_name = pending.pending_until = None
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise invalid from None
        complete_guest_conversion(db, request, user)
    else:
        revoke_user_sessions(db, user)
    if user.totp_enabled or (user.role == UserRole.ADMIN and get_settings().auth_require_admin_mfa):
        db.commit()
        return EmailVerifiedResponse(status="verified")
    return EmailVerifiedResponse(status="verified", session=session_response(start_session(user, response, db)))


@router.post("/reset-password", dependencies=[PublicAuthOrigin])
def reset_password(payload: PasswordResetRequest, request: Request, response: Response, db: Database) -> dict[str, str]:
    limit_auth_attempt(db, request, "reset", payload.token)
    user = consume_action_token(db, payload.token, RESET)
    if not user.email_verified:
        raise HTTPException(400, "This link is invalid or expired. Request a new one.")
    user.password_hash = hash_password(payload.password)
    user.totp_pending_secret = None
    user.totp_pending_expires_at = None
    revoke_user_sessions(db, user)
    db.commit()
    clear_session_cookie(response)
    return {"status": "password_reset"}


def lock_mfa_user(auth: AuthenticatedSession, request: Request, db: Session) -> User:
    if auth.user.is_guest:
        raise HTTPException(403, "Create an account to use this feature.")
    limit_auth_attempt(db, request, "mfa", str(auth.user.id))
    db.scalar(select(User).where(User.id == auth.user.id).with_for_update().execution_options(populate_existing=True))
    return read_session(request, db).user


@router.post("/mfa/setup")
def setup_mfa(payload: ReauthenticateRequest, request: Request, auth: CurrentSession, db: Database) -> dict[str, str]:
    user = lock_mfa_user(auth, request, db)
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    if user.totp_enabled:
        raise HTTPException(409, "An authenticator is already enabled")
    secret = begin_enrollment(user)
    db.commit()
    return {"secret": secret}


@router.post("/mfa/confirm", response_model=AuthResponse, response_model_exclude_unset=True)
def confirm_mfa(payload: MFAConfirmRequest, request: Request, response: Response, auth: CurrentSession, db: Database) -> AuthResponse:
    user = lock_mfa_user(auth, request, db)
    confirm_enrollment(user, payload.code)
    revoke_user_sessions(db, user)
    return session_response(start_session(user, response, db, mfa_verified=True))


@router.post("/mfa/disable", response_model=AuthResponse, response_model_exclude_unset=True)
def disable_mfa(payload: MFADisableRequest, request: Request, response: Response, auth: CurrentSession, db: Database) -> AuthResponse:
    user = lock_mfa_user(auth, request, db)
    if get_settings().auth_require_admin_mfa and user.role == UserRole.ADMIN:
        raise HTTPException(403, "Administrator MFA is required")
    if not verify_password(payload.password, user.password_hash) or not consume_code(db, user, payload.code):
        raise HTTPException(403, "Invalid password or authenticator code")
    user.totp_secret = None
    user.totp_last_counter = None
    revoke_user_sessions(db, user)
    return session_response(start_session(user, response, db))
