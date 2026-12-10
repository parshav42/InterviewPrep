from datetime import timedelta
from math import ceil

from fastapi import HTTPException, Request
from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.security import as_utc, keyed_digest, utcnow
from app.core.config import get_settings
from app.db.models.user import AuthRateLimit

# Window in seconds, per-address attempts, per-account or token attempts.
POLICIES = {
    "login": (600, 40, 10),
    "register": (3600, 20, 5),
    "verify": (900, 40, 8),
    "resend": (3600, 20, 5),
    "forgot": (3600, 20, 5),
    "reset": (900, 30, 8),
    "mfa": (600, 30, 10),
}

EMAIL_RESEND_SECONDS = 60


def reserve_email_verification_send(
    db: Session, email: str, *, restart: bool = False, reject_on_cooldown: bool = True,
) -> int:
    now = utcnow()
    expires_at = now + timedelta(seconds=EMAIL_RESEND_SECONDS)
    key = keyed_digest("email-verification-cooldown", email)
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    table = AuthRateLimit.__table__
    reserved = db.scalar(insert(table).values(bucket=key, attempts=1, expires_at=expires_at)
        .on_conflict_do_update(
            index_elements=[table.c.bucket],
            set_={"expires_at": expires_at},
            where=None if restart else table.c.expires_at <= now,
        ).returning(table.c.bucket))
    if reserved is not None:
        return 0
    retry_after = max(1, ceil((as_utc(db.get(AuthRateLimit, key).expires_at) - now).total_seconds()))
    if reject_on_cooldown:
        raise HTTPException(429, "Wait before requesting another code.", headers={"Retry-After": str(retry_after)})
    return retry_after


def limit_auth_attempt(db: Session, request: Request, action: str, identifier: str) -> None:
    window, address_limit, identifier_limit = POLICIES[action]
    address = request.client.host if request.client else "unknown"
    limit_attempts(db, f"auth-limit:{action}", window, (
        ("address", address, address_limit), ("subject", identifier, identifier_limit),
    ))


def limit_guest_signup(db: Session, request: Request) -> None:
    settings = get_settings()
    address = request.client.host if request.client else "unknown"
    limit_attempts(db, "guest-signup", 86400, (
        ("address", address, settings.guest_signups_per_ip_per_day), ("site", "all", settings.guest_signups_per_day),
    ))


def limit_guest_action(db: Session, user, action: str, limit: int) -> None:
    if user.is_guest:
        limit_attempts(db, f"guest-action:{action}", get_settings().guest_session_days * 86400, (
            ("subject", str(user.id), limit),
        ))


def limit_attempts(db: Session, scope: str, window: int, buckets: tuple[tuple[str, str, int], ...]) -> None:
    now = utcnow()
    expires = now + timedelta(seconds=window)
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    table = AuthRateLimit.__table__

    for dimension, value, limit in buckets:
        key = keyed_digest(f"{scope}:{dimension}", value)
        expired = table.c.expires_at <= now
        hit = db.execute(
            insert(table).values(bucket=key, attempts=1, expires_at=expires)
            .on_conflict_do_update(
                index_elements=[table.c.bucket],
                set_={
                    "attempts": case((expired, 1), else_=table.c.attempts + 1),
                    "expires_at": case((expired, expires), else_=table.c.expires_at),
                },
                where=expired | (table.c.attempts < limit),
            )
            .returning(table.c.expires_at)
        ).scalar_one_or_none()
        if hit is None:
            reset = db.get(AuthRateLimit, key).expires_at
            db.commit()
            retry_after = max(1, ceil((as_utc(reset) - now).total_seconds()))
            raise HTTPException(429, "Too many attempts. Try again shortly.", headers={"Retry-After": str(retry_after)})
    db.commit()
    # Release the active bucket locks before removing other expired buckets.
    db.execute(delete(AuthRateLimit).where(AuthRateLimit.expires_at <= now))
    db.commit()
