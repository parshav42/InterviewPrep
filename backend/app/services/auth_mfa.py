import hmac
from datetime import timedelta

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import as_utc, utcnow
from app.db.models.user import User


def cipher() -> Fernet:
    key = get_settings().auth_totp_encryption_key
    if not key:
        raise HTTPException(503, "Authenticator setup is unavailable")
    return Fernet(key.get_secret_value())


def begin_enrollment(user: User) -> str:
    secret = pyotp.random_base32()
    user.totp_pending_secret = cipher().encrypt(secret.encode()).decode()
    user.totp_pending_expires_at = utcnow() + timedelta(minutes=10)
    return secret


def matching_counter(encrypted_secret: str, code: str) -> int | None:
    try:
        secret = cipher().decrypt(encrypted_secret.encode()).decode()
    except InvalidToken as error:
        raise HTTPException(503, "Authenticator verification is unavailable") from error
    totp = pyotp.TOTP(secret)
    counter = int(utcnow().timestamp()) // totp.interval
    return next(
        (step for step in (counter, counter - 1, counter + 1)
         if hmac.compare_digest(totp.generate_otp(step), code)),
        None,
    )


def consume_code(db: Session, user: User, code: str) -> bool:
    if not user.totp_secret:
        return False
    matched = matching_counter(user.totp_secret, code)
    if matched is None:
        return False
    return db.execute(
        update(User)
        .where(
            User.id == user.id, User.totp_secret == user.totp_secret,
            or_(User.totp_last_counter.is_(None), User.totp_last_counter < matched),
        )
        .values(totp_last_counter=matched)
    ).rowcount == 1


def confirm_enrollment(user: User, code: str) -> None:
    if (
        user.totp_secret or not user.totp_pending_secret or not user.totp_pending_expires_at
        or as_utc(user.totp_pending_expires_at) <= utcnow()
    ):
        raise HTTPException(400, "Start authenticator setup again")
    counter = matching_counter(user.totp_pending_secret, code)
    if counter is None:
        raise HTTPException(400, "Invalid authenticator code")
    user.totp_secret = user.totp_pending_secret
    user.totp_pending_secret = None
    user.totp_pending_expires_at = None
    user.totp_last_counter = counter
