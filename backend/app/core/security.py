import hmac
import secrets
from datetime import datetime, timezone
from hashlib import sha256
from threading import BoundedSemaphore

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import get_settings

password_hash = PasswordHash.recommended()
_password_slots = BoundedSemaphore(2)


def hash_password(password: str) -> str:
    with _password_slots:
        return password_hash.hash(password)


DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def verify_password(password: str, hashed_password: str) -> bool:
    with _password_slots:
        try:
            return password_hash.verify(password, hashed_password)
        except (UnknownHashError, ValueError):
            return False


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def random_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def keyed_digest(purpose: str, value: str) -> str:
    return hmac.new(
        get_settings().jwt_secret.encode(), f"{purpose}:{value}".encode(), sha256,
    ).hexdigest()
