import asyncio
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.core.config import get_settings
from app.core.auth_rate_limit import limit_guest_action
from app.db.database import SessionLocal, get_db
from app.db.models.domain import Resume
from app.db.models.user import User
from app.schemas.domain import ResumeDetail, ResumeResponse
from app.services.llm.base import LLMResult
from app.services.llm.factory import get_structured_llm_service
from app.services.llm.qwen_provider import LLMProviderError
from app.services.resume_service import basic_resume_suggestions, extract_resume_text, parse_profile
from app.services.storage_service import PrivateStorage
from app.services.usage_service import record_ai_usage
from app.services.product_analytics import emit_event

router = APIRouter(prefix="/api/resumes", tags=["resumes"])
logger = logging.getLogger(__name__)
ALLOWED = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
REVIEW_TIMEOUT_SECONDS = 75
REVIEW_STALE_AFTER = timedelta(minutes=2)


def review_in_progress(resume: Resume) -> bool:
    updated_at = resume.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return (
        resume.parsed_profile_json.get("resume_review_status") == "processing"
        and datetime.now(timezone.utc) - updated_at < REVIEW_STALE_AFTER
    )


def resume_response(resume: Resume, schema: type[ResumeResponse] = ResumeResponse) -> ResumeResponse:
    response = schema.model_validate(resume)
    profile = response.parsed_profile_json
    suggestions = profile.get("resume_improvements")
    if profile.get("resume_review_status") == "complete" and suggestions:
        return response
    suggestions = suggestions or basic_resume_suggestions(resume.extracted_text, profile)
    review_status = "basic" if suggestions else "unavailable"
    if review_in_progress(resume):
        review_status = "processing"
    response.parsed_profile_json = {**profile, "resume_review_status": review_status, "resume_improvements": suggestions}
    return response


async def prepare_resume(user_id: UUID, resume_id: UUID, text: str, fallback: dict, started_at: datetime) -> None:
    result = None
    try:
        async with asyncio.timeout(REVIEW_TIMEOUT_SECONDS):
            profile, result = await get_structured_llm_service().analyze_resume(text)
    except LLMProviderError as exc:
        logger.warning(
            "Resume review via %s failed (%s, HTTP status %s)",
            get_settings().llm_provider, exc.error_type, exc.status_code,
        )
        parsed = fallback
    except (ValueError, TimeoutError) as exc:
        logger.warning("Resume review could not finish (%s)", type(exc).__name__)
        parsed = fallback
    else:
        parsed = {**fallback, **profile.model_dump(exclude_none=True)}
        parsed["skills"] = list(dict.fromkeys(profile.skills + fallback["skills"]))
        parsed["summary"] = profile.summary or fallback["summary"]
        parsed["experience_years"] = profile.experience_years or fallback["experience_years"]
        questions = [" ".join(item.split()) for item in profile.interview_questions]
        parsed["interview_questions"] = [question for question in questions if 5 <= len(question) <= 300 and question.endswith("?")][:3]
        parsed["resume_improvements"] = [" ".join(item.split()) for item in profile.resume_improvements if item.strip()][:5]
    if result is not None and parsed["resume_improvements"]:
        parsed["resume_review_status"] = "complete"
    else:
        parsed = {**parsed, "resume_review_status": "basic", "resume_improvements": fallback["resume_improvements"]}
    await run_in_threadpool(save_resume_analysis, user_id, resume_id, parsed, started_at, result)


def save_resume_analysis(
    user_id: UUID, resume_id: UUID, parsed: dict, started_at: datetime, result: LLMResult | None,
) -> None:
    with SessionLocal() as db:
        updated = db.execute(
            update(Resume).where(
                Resume.id == resume_id, Resume.user_id == user_id,
                Resume.deleted_at.is_(None), Resume.updated_at == started_at,
            )
            .values(parsed_profile_json=parsed)
        )
        if updated.rowcount and result is not None:
            record_ai_usage(db, user_id=user_id, interview_id=None, request_type="resume_analysis", result=result)
        else:
            db.commit()


@router.post("/upload", response_model=ResumeDetail, status_code=status.HTTP_201_CREATED)
def upload_resume(
    file: UploadFile, request: Request, background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
) -> ResumeDetail:
    filename = file.filename or "resume"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED or file.content_type not in (ALLOWED[suffix], "application/octet-stream"):
        raise HTTPException(status_code=415, detail="Only PDF and DOCX resumes are accepted")
    limit_guest_action(db, user, "resume_review", 3)
    max_bytes = get_settings().max_resume_size_bytes
    content = file.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="Resume exceeds the 10MB limit")
    try:
        text = extract_resume_text(content, filename).replace("\x00", "")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail="Could not read this resume. Upload a fresh copy of the file.") from exc
    if not any(character.isalnum() for character in text):
        file_format = suffix[1:].upper()
        raise HTTPException(status_code=422, detail=f"Could not extract text from this {file_format}. Upload a copy with readable text.")

    parsed = parse_profile(text)
    parsed["interview_questions"] = []
    parsed["resume_improvements"] = basic_resume_suggestions(text, parsed)
    parsed["resume_review_status"] = "processing"
    storage = PrivateStorage()
    key = storage.create_key(user.id, suffix)
    resume = Resume(user_id=user.id, original_filename=filename[:255], file_type=ALLOWED[suffix], file_size=len(content), storage_key=key, extracted_text=text, parsed_profile_json=parsed)
    try:
        storage.put(key, content)
        db.add(resume)
        emit_event(db, "resume_uploaded", request=request, user=user)
        db.commit()
    except Exception:
        db.rollback()
        try:
            storage.delete(key)
        except Exception:
            logger.exception("Could not clean up a failed resume upload")
        raise
    background_tasks.add_task(prepare_resume, user.id, resume.id, text, parsed, resume.updated_at)
    response = ResumeDetail.model_validate(resume)
    response.extracted_text_preview = text[:500]
    response.parsed = parsed
    return response


@router.get("", response_model=list[ResumeResponse])
def list_resumes(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> list[ResumeResponse]:
    resumes = db.scalars(select(Resume).where(Resume.user_id == user.id, Resume.deleted_at.is_(None)).order_by(Resume.uploaded_at.desc()))
    return [resume_response(resume) for resume in resumes]


@router.get("/{resume_id}", response_model=ResumeDetail)
def get_resume(resume_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> ResumeResponse:
    resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id, Resume.deleted_at.is_(None)))
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume_response(resume, ResumeDetail)


@router.post("/{resume_id}/review", response_model=ResumeResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_resume_review(
    resume_id: UUID, background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
) -> ResumeResponse:
    limit_guest_action(db, user, "resume_review", 3)
    # Acquire the row for the claim on both PostgreSQL and SQLite.
    resume = db.scalar(
        update(Resume)
        .where(Resume.id == resume_id, Resume.user_id == user.id, Resume.deleted_at.is_(None))
        .values(updated_at=Resume.updated_at)
        .returning(Resume)
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    if review_in_progress(resume) or (
        resume.parsed_profile_json.get("resume_review_status") == "complete" and resume.parsed_profile_json.get("resume_improvements")
    ):
        return resume_response(resume)
    text = resume.extracted_text
    profile = parse_profile(text)
    suggestions = basic_resume_suggestions(text, profile)
    if not suggestions:
        raise HTTPException(status_code=422, detail="Upload a readable resume to start a review.")
    resume.parsed_profile_json = {
        **resume.parsed_profile_json, **profile,
        "resume_review_status": "processing", "resume_improvements": suggestions,
    }
    resume.updated_at = datetime.now(timezone.utc)
    db.commit()
    background_tasks.add_task(prepare_resume, user.id, resume.id, text, resume.parsed_profile_json, resume.updated_at)
    return resume_response(resume)


@router.delete("/{resume_id}", status_code=204)
def delete_resume(resume_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id, Resume.deleted_at.is_(None)))
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    try:
        PrivateStorage().delete(resume.storage_key)
    except (OSError, BotoCoreError, ClientError) as exc:
        raise HTTPException(status_code=503, detail="Could not remove the stored resume. Please try again.") from exc
    resume.deleted_at = datetime.now(timezone.utc)
    db.commit()
