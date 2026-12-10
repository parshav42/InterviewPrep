from typing import Annotated

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.db.database import get_db
from app.db.models.user import User
from app.db.models.domain import AdminAuditLog, AIUsage, AnalyticsEvent, Answer, Credit, CreditTransaction, Feedback, Interview, InterviewMedia, InterviewQuestion, Job, PaymentOrder, ProductFeedback, Resume
from app.schemas.auth import TargetRoleUpdate, UserResponse
from app.services.storage_service import PrivateStorage

router = APIRouter(prefix="/api/user", tags=["user"])


@router.get("/profile", response_model=UserResponse)
def profile(user: Annotated[User, Depends(current_user)]) -> UserResponse:
    return user


@router.get("/credits")
def credits(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    credit = db.scalar(select(Credit).where(Credit.user_id == user.id))
    balance = credit.balance_minutes if credit else 0
    return {"balance_minutes": balance, "balance_interviews": balance}


@router.put("/target-role", response_model=UserResponse)
def save_target_role(payload: TargetRoleUpdate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> User:
    user.target_role = payload.target_role
    db.commit()
    return user


@router.patch("/profile", response_model=UserResponse)
def update_profile(full_name: str, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> UserResponse:
    user.full_name = full_name.strip()
    db.commit()
    db.refresh(user)
    return user


@router.delete("/account", status_code=204)
def delete_account(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    remove_practice_data(user, db)
    for model in (PaymentOrder, CreditTransaction, Credit):
        db.execute(delete(model).where(model.user_id == user.id))
    db.execute(delete(AdminAuditLog).where(AdminAuditLog.admin_user_id == user.id))
    db.delete(user)
    db.commit()


@router.delete("/data")
def delete_user_data(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> dict[str, dict[str, int]]:
    removed = remove_practice_data(user, db)
    user.target_role = None
    db.commit()
    return {"removed": removed}


def remove_practice_data(user: User, db: Session) -> dict[str, int]:
    interview_ids = db.scalars(select(Interview.id).where(Interview.user_id == user.id)).all()
    answer_ids = db.scalars(select(Answer.id).where(Answer.user_id == user.id)).all()
    resume_keys = db.scalars(select(Resume.storage_key).where(Resume.user_id == user.id)).all()
    media_keys = db.scalars(select(InterviewMedia.storage_key).where(InterviewMedia.user_id == user.id)).all()
    if resume_keys or media_keys:
        try:
            storage = PrivateStorage()
            for key in (*resume_keys, *media_keys):
                storage.delete(key)
        except (OSError, BotoCoreError, ClientError) as exc:
            raise HTTPException(status_code=503, detail="Could not remove all stored files. Please try again.") from exc
    removed = {
        "resumes": len(resume_keys),
        "jobs": len(db.scalars(select(Job.id).where(Job.user_id == user.id)).all()),
        "interviews": len(interview_ids),
    }
    if answer_ids:
        db.query(Feedback).filter(Feedback.answer_id.in_(answer_ids)).delete(synchronize_session=False)
    db.query(Answer).filter(Answer.user_id == user.id).delete(synchronize_session=False)
    if interview_ids:
        db.execute(delete(ProductFeedback).where(ProductFeedback.interview_id.in_(interview_ids)))
        db.query(InterviewQuestion).filter(InterviewQuestion.interview_id.in_(interview_ids)).delete(synchronize_session=False)
    db.execute(delete(AnalyticsEvent).where(AnalyticsEvent.user_id == user.id))
    db.execute(delete(AIUsage).where(AIUsage.user_id == user.id))
    db.execute(delete(InterviewMedia).where(InterviewMedia.user_id == user.id))
    db.query(Interview).filter(Interview.user_id == user.id).delete(synchronize_session=False)
    db.query(Job).filter(Job.user_id == user.id).delete(synchronize_session=False)
    db.query(Resume).filter(Resume.user_id == user.id).delete(synchronize_session=False)
    return removed


@router.get("/export")
def export_account(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> JSONResponse:
    resumes = db.scalars(select(Resume).where(Resume.user_id == user.id)).all()
    jobs = db.scalars(select(Job).where(Job.user_id == user.id)).all()
    interviews = db.scalars(select(Interview).where(Interview.user_id == user.id)).all()
    return JSONResponse({"account": {"id": str(user.id), "email": user.email, "full_name": user.full_name, "target_role": user.target_role}, "resumes": [{"id": str(item.id), "filename": item.original_filename, "uploaded_at": item.uploaded_at.isoformat()} for item in resumes], "jobs": [{"id": str(item.id), "title": item.title, "created_at": item.created_at.isoformat()} for item in jobs], "interviews": [{"id": str(item.id), "status": item.status, "created_at": item.created_at.isoformat()} for item in interviews]})
