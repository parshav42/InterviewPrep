import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.security import hash_password
from app.core.sessions import revoke_user_sessions
from app.db.database import SessionLocal
from app.db.models.user import User, UserRole


def main() -> None:
    password = os.environ.get("SEED_ADMIN_PASSWORD")
    if not password:
        raise SystemExit("Set SEED_ADMIN_PASSWORD in the environment; it is never hard-coded.")
    with SessionLocal() as db:
        email = os.environ.get("SEED_ADMIN_EMAIL", "admin@example.com").lower()
        old_email = os.environ.get("SEED_ADMIN_OLD_EMAIL")
        old_email = old_email.lower().strip() if old_email else None

        user = db.scalar(select(User).where(User.email == email))
        if not user and old_email:
            user = db.scalar(select(User).where(User.email == old_email))
        if not user:
            user = db.scalar(select(User).where(User.role == UserRole.ADMIN).order_by(User.created_at))

        if user:
            conflicting_user = db.scalar(select(User).where(User.email == email))
            if conflicting_user and conflicting_user.id != user.id:
                raise SystemExit(f"Email {email} is already assigned to another account.")
            user.email = email
            user.password_hash = hash_password(password)
            user.role = UserRole.ADMIN
            user.is_active = True
            user.email_verified = True
            revoke_user_sessions(db, user)
        else:
            db.add(User(email=email, password_hash=hash_password(password), full_name="InterviewAI Admin", role=UserRole.ADMIN, email_verified=True))
        db.commit()
        print(f"Admin account ready: {email}")


if __name__ == "__main__":
    main()
