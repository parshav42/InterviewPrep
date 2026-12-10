from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.sessions import AuthenticatedSession, read_session
from app.db.database import get_db
from app.db.models.user import User, UserRole


def current_session(request: Request, db: Annotated[Session, Depends(get_db)]) -> AuthenticatedSession:
    return read_session(request, db)


def current_user(auth: Annotated[AuthenticatedSession, Depends(current_session)]) -> User:
    return auth.user


def registered_user(user: Annotated[User, Depends(current_user)]) -> User:
    if user.is_guest:
        raise HTTPException(403, "Create an account to use this feature.")
    return user


def admin_user(auth: Annotated[AuthenticatedSession, Depends(current_session)]) -> User:
    if auth.user.role != UserRole.ADMIN:
        raise HTTPException(403, "Admin access required")
    if get_settings().auth_require_admin_mfa and auth.session.mfa_verified_at is None:
        raise HTTPException(403, "Administrator MFA enrollment required")
    return auth.user
