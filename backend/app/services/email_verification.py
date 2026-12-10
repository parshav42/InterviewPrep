from datetime import timedelta
import hmac
from secrets import randbelow
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.security import as_utc, keyed_digest, random_token, token_digest, utcnow
from app.db.models.user import AuthActionToken, EmailVerificationChallenge, User


CODE_SECONDS = 300
MAX_ATTEMPTS = 5
VERIFY_PROOF = "verify-email-proof"
PROOF_MINUTES = 30


def new_verification_proof(db: Session, user_id: UUID | None) -> str:
    token = random_token()
    # Keep duplicate signup responses identical in shape and leave their proofs unusable.
    if user_id is not None:
        db.execute(delete(AuthActionToken).where(
            AuthActionToken.user_id == user_id, AuthActionToken.purpose == VERIFY_PROOF,
        ))
        db.add(AuthActionToken(
            token_digest=token_digest(token), user_id=user_id, purpose=VERIFY_PROOF,
            expires_at=utcnow() + timedelta(minutes=PROOF_MINUTES),
        ))
    return token


def code_digest(user_id: UUID, nonce: UUID, code: str) -> str:
    return keyed_digest("verify-email-code", f"{user_id}:{nonce}:{code}")


def issue_verification_code(db: Session, user_id: UUID, *, pending: dict | None = None) -> str:
    previous = db.get(EmailVerificationChallenge, user_id)
    code = f"{randbelow(1_000_000):06d}"
    while previous and hmac.compare_digest(previous.code_digest, code_digest(user_id, previous.nonce, code)):
        code = f"{randbelow(1_000_000):06d}"
    nonce = uuid4()
    values = {
        "nonce": nonce, "code_digest": code_digest(user_id, nonce, code),
        "expires_at": utcnow() + timedelta(seconds=CODE_SECONDS), "attempts": 0, "consumed_at": None,
        **(pending or {}),
    }
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    table = EmailVerificationChallenge.__table__
    db.execute(insert(table).values(user_id=user_id, **values).on_conflict_do_update(
        index_elements=[table.c.user_id], set_=values,
    ))
    return code


def stage_guest_conversion(db: Session, user_id: UUID, email: str, password_hash: str, full_name: str) -> str | None:
    if db.scalar(select(User.id).where(User.email == email)):
        return None
    now = utcnow()
    db.execute(update(EmailVerificationChallenge).where(
        EmailVerificationChallenge.pending_email == email, EmailVerificationChallenge.pending_until <= now,
    ).values(pending_email=None, pending_password_hash=None, pending_full_name=None, pending_until=None)
        .execution_options(synchronize_session=False))
    if db.scalar(select(EmailVerificationChallenge.user_id).where(
        EmailVerificationChallenge.pending_email == email, EmailVerificationChallenge.user_id != user_id,
    )):
        return None
    guest = db.scalar(select(User).where(User.id == user_id, User.is_guest.is_(True)).with_for_update())
    if not guest:
        return None
    return issue_verification_code(db, user_id, pending={
        "pending_email": email, "pending_password_hash": password_hash, "pending_full_name": full_name,
        "pending_until": now + timedelta(minutes=PROOF_MINUTES),
    })


def find_verification_user(db: Session, email: str) -> User | None:
    registered = db.scalar(select(User).where(User.email == email).with_for_update())
    if registered:
        return registered if registered.is_active and not registered.email_verified else None
    guest = db.scalar(select(User).join(EmailVerificationChallenge, EmailVerificationChallenge.user_id == User.id).where(
        EmailVerificationChallenge.pending_email == email, EmailVerificationChallenge.pending_until > utcnow(),
        User.is_guest.is_(True), User.is_active.is_(True),
    ).with_for_update(of=User))
    if guest:
        challenge = db.get(EmailVerificationChallenge, guest.id)
        if challenge and challenge.pending_email == email and as_utc(challenge.pending_until) > utcnow():
            return guest
    return None


def check_verification_code(db: Session, user_id: UUID, code: str) -> str:
    challenge = db.get(EmailVerificationChallenge, user_id)
    if not challenge or challenge.consumed_at is not None:
        return "invalid"

    now = utcnow()
    matches = hmac.compare_digest(challenge.code_digest, code_digest(user_id, challenge.nonce, code))
    if as_utc(challenge.expires_at) <= now:
        return "expired" if matches else "invalid"
    if challenge.attempts >= MAX_ATTEMPTS:
        return "locked" if matches else "invalid"

    recorded = db.execute(update(EmailVerificationChallenge).where(
        EmailVerificationChallenge.user_id == user_id,
        EmailVerificationChallenge.nonce == challenge.nonce,
        EmailVerificationChallenge.expires_at > now,
        EmailVerificationChallenge.consumed_at.is_(None),
        EmailVerificationChallenge.attempts < MAX_ATTEMPTS,
    ).values(attempts=EmailVerificationChallenge.attempts + 1, consumed_at=now if matches else None)
        .execution_options(synchronize_session=False))
    if not recorded.rowcount:
        return "invalid"
    if matches:
        return "verified"
    db.commit()
    return "invalid"
