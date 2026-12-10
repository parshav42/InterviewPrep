import asyncio
from datetime import datetime, timezone
import json
import logging
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.db.database import SessionLocal, get_db
from app.db.models.domain import AnalyticsEvent, Answer, Credit, Feedback, Interview, InterviewQuestion, InterviewStatus, Job, ProductFeedback, Resume
from app.db.models.user import User
from app.schemas.domain import AnswerCreate, AnswerResponse, FeedbackResponse, InterviewCreate, InterviewResponse, InterviewSessionResponse, QuestionResponse
from app.schemas.ai import FinalFeedback, QuestionOutput
from app.services.llm.base import LLMResult
from app.services.llm.factory import get_structured_llm_service
from app.services.llm.interview_prompts import interview_format, normalized_text
from app.services.llm.qwen_provider import LLMProviderError
from app.services.usage_service import record_ai_usage
from app.middleware.llm_rate_limit import check_llm_rate_limit
from app.core.config import get_settings
from app.core.auth_rate_limit import limit_guest_action
from app.services.credit_service import debit_interviews
from app.services.interview_questions import INTERVIEW_CLOSINGS, OPENING_QUESTION_COUNT, ready_question, related_question
from app.services.voice_service import INTERVIEW_VOICES, ElevenLabsTextToSpeechProvider
from app.services.product_analytics import consented_visitor, device_category, emit_event, role_category

router = APIRouter(prefix="/api/interviews", tags=["interviews"])
logger = logging.getLogger(__name__)
preparing_questions: dict[UUID, asyncio.Task] = {}
grading_interviews: set[UUID] = set()
INTERVIEW_LANGUAGE_GUIDANCE = {
    "en": "English. Ask the question in English.",
    "hi": "Hindi. Write the spoken question in natural Hindi using Devanagari. Keep technical names and code as needed.",
}


def owned_interview(interview_id: UUID, user_id: UUID, db: Session) -> Interview:
    interview = db.scalar(select(Interview).where(Interview.id == interview_id, Interview.user_id == user_id))
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    return interview


def fallback_final_feedback(evaluations: list[Feedback], submitted: int) -> FinalFeedback:
    if not evaluations:
        summary = "Your answers were saved, but the analysis service couldn’t score them." if submitted else "No answers were submitted for feedback."
        return FinalFeedback(overall_score=0, summary=summary, strengths=[], weaknesses=[], recommended_practice=[])

    scores = [
        (item.technical_score + item.communication_score + item.relevance_score + item.clarity_score + item.confidence_score) / 5
        for item in evaluations
    ]
    summary = "Your feedback is based on all submitted answers."
    if len(evaluations) < submitted:
        summary = f"This feedback covers {len(evaluations)} of your {submitted} submitted answers."
    return FinalFeedback(
        overall_score=round(sum(scores) / len(scores), 1),
        summary=summary,
        strengths=list(dict.fromkeys(text for item in evaluations for text in item.strengths if isinstance(text, str)))[:5],
        weaknesses=list(dict.fromkeys(text for item in evaluations for text in item.weaknesses if isinstance(text, str)))[:5],
        recommended_practice=list(dict.fromkeys(text for item in evaluations for text in item.suggestions if isinstance(text, str)))[:5],
    )


def classify_answer(text: str) -> str:
    cleaned = normalized_text(text)
    if not cleaned:
        return "empty"
    skip_commands = (
        "next", "next question", "skip", "skip this question", "pass", "move on",
        "can we move on", "can we move on to the next question",
        "अगला सवाल", "अगला प्रश्न", "इस सवाल को छोड़ दें", "स्किप",
    )
    cleaned = cleaned.removesuffix(" please").removeprefix("please ").removeprefix("sorry ")
    if cleaned in skip_commands:
        return "skip"
    if cleaned in {
        "i don t know", "i do not know", "i dont know", "don t know", "dont know", "no idea",
        "not sure", "i m not sure", "i am not sure", "idk", "i don t remember", "i do not remember",
        "मुझे नहीं पता", "मुझे पता नहीं", "पता नहीं", "मुझे याद नहीं",
    }:
        return "give_up"
    if len(cleaned.split()) < 5:
        return "short"
    return "normal"


def classify_answer_quality(answer_text: str) -> str:
    cleaned = " ".join(str(answer_text or "").strip().split())
    normalized = cleaned.lower()
    if not cleaned:
        return "vague"
    if classify_answer(cleaned) == "give_up" or normalized in {"unsure", "i can't answer", "i cannot answer"}:
        return "vague"
    emotional_patterns = ("frustrated", "annoyed", "nervous", "upset", "angry", "confused", "stressed", "panicked", "overwhelmed", "lost", "sorry", "feels bad", "feeling bad", "bad experience")
    if any(pattern in normalized for pattern in emotional_patterns):
        return "emotional"
    if len(cleaned.split()) < 10:
        return "short"
    strong_keywords = ("project", "design", "metrics", "team", "customer", "experience", "implementation", "architecture", "analysis", "leadership", "python", "performance", "data", "resume", "process", "impact", "outcome", "measurable", "improve", "tradeoff", "problem", "solution")
    if len(cleaned.split()) >= 8 and any(keyword in normalized for keyword in strong_keywords):
        return "strong"
    return "normal"


def _jaccard_similarity(left: str, right: str) -> float:
    left_tokens = {token for token in normalized_text(left).split() if token}
    right_tokens = {token for token in normalized_text(right).split() if token}
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    union = left_tokens | right_tokens
    if not union:
        return 0.0
    intersection = left_tokens & right_tokens
    return len(intersection) / len(union)


def interview_role(interview: Interview, user: User, db: Session) -> str | None:
    job = db.get(Job, interview.job_id) if interview.job_id else None
    return job.title if job else user.target_role


def ready_interview_question(interview: Interview, user: User, db: Session, number: int) -> InterviewQuestion:
    title = interview_role(interview, user, db) if number > 1 else None
    role = f"the {title} role" if title else "this role"
    if interview.language == "hi":
        role = f"{title} की भूमिका" if title else "इस भूमिका"
    category, question = ready_question(interview.interview_type, interview.difficulty, number, role, interview.language)
    return InterviewQuestion(
        interview_id=interview.id, question_number=number, question_text=question,
        category=category, difficulty=interview.difficulty,
    )


def question_limit(interview: Interview) -> int:
    return interview.question_limit or get_settings().max_interview_questions


def interviewer_context(
    interview: Interview, user: User, db: Session, instruction: str, *,
    include_prepared: bool = False, evaluation_turn: int | None = None, quality: str | None = None,
) -> str:
    resume = db.get(Resume, interview.resume_id) if interview.resume_id else None
    profile = {
        key: value for key, value in (resume.parsed_profile_json or {}).items()
        if key not in {"resume_improvements", "resume_review_status"}
    } if resume and not resume.deleted_at else {}
    resume_text = resume.extracted_text[:8000] if resume and not resume.deleted_at and not profile.get("interview_questions") else ""
    job = db.get(Job, interview.job_id) if interview.job_id else None
    turn_context = ""
    if include_prepared:
        questions = db.scalars(select(InterviewQuestion).where(
            InterviewQuestion.interview_id == interview.id,
        ).order_by(InterviewQuestion.question_number))
        turn_context = "Questions already selected:\n" + "\n".join(
            f"Q{item.question_number} ({item.category}): {item.question_text}" for item in questions
        ) + "\n"
    elif evaluation_turn is not None:
        turn_context = f"Question number: {evaluation_turn}\nLast answer quality: {quality or 'none'}\n"
    return (
        f"Candidate name: {user.full_name}\n"
        f"Role: {job.title if job else user.target_role or 'Target role'}\n"
        f"Interview type: {interview.interview_type}\n"
        f"Interview language: {INTERVIEW_LANGUAGE_GUIDANCE[interview.language]}\n"
        f"Difficulty: {interview.difficulty}\n"
        f"Maximum questions: {question_limit(interview)}\n"
        f"Instruction: {instruction}\n"
        f"{turn_context}"
        f"Resume summary (includes optional topic ideas): {str(profile)[:2400]}\n"
        f"Job analysis: {str(job.parsed_analysis_json if job else {})[:1000]}\n"
        f"Job description: {(job.job_description if job else '')[:2400]}\n"
        f"Resume text for extra context: {resume_text[:2000]}"
    )


@router.post("", response_model=InterviewResponse, status_code=201)
def create_interview(payload: InterviewCreate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> Interview:
    settings = get_settings()
    if user.is_guest:
        if payload.duration_target_minutes > settings.guest_max_interview_minutes:
            raise HTTPException(422, f"Guest interviews are limited to {settings.guest_max_interview_minutes} minutes.")
        limit_guest_action(db, user, "interview_draft", 12)
        balance = db.scalar(select(Credit.balance_minutes).where(Credit.user_id == user.id))
        if not balance:
            raise HTTPException(402, "Create an account to continue practising.")
    if not payload.resume_id:
        raise HTTPException(status_code=422, detail="A resume is required to start an interview")
    if not db.scalar(select(Resume).where(Resume.id == payload.resume_id, Resume.user_id == user.id, Resume.deleted_at.is_(None))):
        raise HTTPException(status_code=404, detail="Resume not found")
    if payload.job_id and not db.scalar(select(Job).where(Job.id == payload.job_id, Job.user_id == user.id)):
        raise HTTPException(status_code=404, detail="Job not found")
    interview_fields = payload.model_dump(exclude={"job_description"})
    if not payload.job_id and user.target_role:
        description = payload.job_description.strip()
        job = db.scalar(
            select(Job)
            .where(Job.user_id == user.id, Job.title == user.target_role, Job.job_description == description)
            .order_by(Job.created_at.desc()).limit(1)
        )
        if job is None:
            job = Job(user_id=user.id, title=user.target_role, job_description=description, parsed_analysis_json={})
            db.add(job)
            db.flush()
        interview_fields["job_id"] = job.id
    elif not payload.job_id and payload.job_description.strip():
        raise HTTPException(status_code=422, detail="Save your target role before adding a job description")
    interviewer_voice = INTERVIEW_VOICES[interview_format(payload.interview_type)]
    if not ElevenLabsTextToSpeechProvider(get_settings(), interviewer_voice).available:
        interviewer_voice = None
    interview = Interview(
        user_id=user.id, interviewer_voice=interviewer_voice, **interview_fields,
        question_limit=min(settings.guest_max_interview_questions, settings.max_interview_questions) if user.is_guest else None,
    )
    db.add(interview)
    db.commit()
    db.refresh(interview)
    return interview


@router.get("")
def list_interviews(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    interviews: list[dict] = []
    for interview in db.scalars(select(Interview).where(Interview.user_id == user.id).order_by(Interview.created_at.desc())).all():
        score = interview.overall_score
        if score is None:
            score_row = db.scalar(select(Feedback).join(Answer, Feedback.answer_id == Answer.id).join(InterviewQuestion, Answer.question_id == InterviewQuestion.id).where(InterviewQuestion.interview_id == interview.id).order_by(Feedback.created_at.desc()).limit(1))
            if score_row is not None:
                score = (score_row.technical_score + score_row.communication_score + score_row.relevance_score + score_row.clarity_score + score_row.confidence_score) / 5
        interviews.append({
            "id": interview.id,
            "user_id": interview.user_id,
            "resume_id": interview.resume_id,
            "job_id": interview.job_id,
            "interview_type": interview.interview_type,
            "difficulty": interview.difficulty,
            "duration_target_minutes": interview.duration_target_minutes,
            "started_at": interview.started_at,
            "ended_at": interview.ended_at,
            "duration_seconds": interview.actual_duration_seconds,
            "score": score,
            "created_at": interview.created_at,
        })
    return interviews


def interview_session(interview: Interview, db: Session) -> InterviewSessionResponse:
    response = InterviewSessionResponse.model_validate(interview)
    if interview.status == InterviewStatus.IN_PROGRESS:
        question = unanswered_question(interview.id, db)
        if question:
            response.current_question = QuestionResponse.model_validate(question)
    elif interview.status == InterviewStatus.COMPLETED:
        response.product_feedback_submitted = db.get(ProductFeedback, interview.id) is not None
    return response


@router.get("/{interview_id}", response_model=InterviewSessionResponse)
def get_interview(interview_id: UUID, background_tasks: BackgroundTasks, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> InterviewSessionResponse:
    interview = owned_interview(interview_id, user.id, db)
    if interview.status == InterviewStatus.COMPLETED and interview.final_feedback_json is None:
        db.commit()
        background_tasks.add_task(grade_interview, interview.id)
    return interview_session(interview, db)


@router.post("/{interview_id}/start", response_model=InterviewSessionResponse, dependencies=[Depends(check_llm_rate_limit)])
async def start_interview(interview_id: UUID, request: Request, background_tasks: BackgroundTasks, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> InterviewSessionResponse | Response:
    interview = owned_interview(interview_id, user.id, db)
    if interview.status not in (InterviewStatus.CREATED, InterviewStatus.IN_PROGRESS):
        raise HTTPException(status_code=409, detail="Interview cannot be started")
    existing_question = db.scalar(select(InterviewQuestion.id).where(InterviewQuestion.interview_id == interview.id).limit(1))
    if existing_question and interview.status == InterviewStatus.IN_PROGRESS:
        response = interview_session(interview, db)
        db.commit()
        if not user.is_guest:
            background_tasks.add_task(prepare_interview_questions, interview.id)
        return response
    no_credits = JSONResponse(
        status_code=402,
        content={"detail": "no_credits", "message": "You've used all your interviews. Buy more to continue."},
    )
    # Start, charge, and store the opening questions in one transaction.
    claimed = db.execute(
        update(Interview)
        .where(Interview.id == interview.id, Interview.status == interview.status, Interview.started_at == interview.started_at)
        .values(status=InterviewStatus.IN_PROGRESS, started_at=datetime.now(timezone.utc))
    )
    if not claimed.rowcount:
        db.refresh(interview)
        if interview.status == InterviewStatus.IN_PROGRESS:
            return interview_session(interview, db)
        raise HTTPException(status_code=409, detail="Interview cannot be started")
    try:
        debit_interviews(db, user.id, 1, str(interview.id))
    except HTTPException as exc:
        if exc.status_code == status.HTTP_402_PAYMENT_REQUIRED:
            db.rollback()
            return no_credits
        raise
    if not existing_question:
        count = max(1, min(OPENING_QUESTION_COUNT, question_limit(interview)))
        db.add_all(ready_interview_question(interview, user, db, number) for number in range(1, count + 1))
    db.flush()
    if visitor_id := consented_visitor(request, db):
        interview.analytics_visitor_id = visitor_id
        interview.analytics_device = device_category(request)
        interview.analytics_role = role_category(interview_role(interview, user, db))
        interview.analytics_actor = "guest" if user.is_guest else "registered"
        emit_event(db, "interview_started", request=request, interview=interview, visitor_id=visitor_id,
                   metadata={"target_duration_seconds": interview.duration_target_minutes * 60})
    response = interview_session(interview, db)
    db.commit()
    background_tasks.add_task(prepare_interview_questions, interview.id)
    return response


def lock_interview(db: Session, interview_id: UUID, *, user_id: UUID | None = None) -> bool:
    # A write locks the row on Postgres and also serializes writers on SQLite.
    claim = update(Interview).where(Interview.id == interview_id)
    if user_id is not None:
        claim = claim.where(Interview.user_id == user_id)
    return bool(db.execute(claim.values(status=Interview.status)).rowcount)


async def prepare_interview_questions(interview_id: UUID) -> None:
    if interview_id in preparing_questions:
        return
    try:
        with SessionLocal() as db:
            interview = db.get(Interview, interview_id)
            if not interview or interview.status != InterviewStatus.IN_PROGRESS:
                return
            existing = set(db.scalars(select(InterviewQuestion.question_number).where(InterviewQuestion.interview_id == interview.id)))
            missing = set(range(OPENING_QUESTION_COUNT + 1, question_limit(interview) + 1)) - existing
            if not missing:
                return
            user = db.get(User, interview.user_id)
            context = interviewer_context(interview, user, db, "Prepare the personalized round.", include_prepared=True)

        # No database session is held while Ollama or public search is running.
        service = get_structured_llm_service()
        generation = asyncio.create_task(service.generate_question_batch(
            context, interview_type=interview.interview_type, difficulty=interview.difficulty, count=len(missing),
        ))
        preparing_questions[interview_id] = generation
        questions, result = await generation
        with SessionLocal() as db:
            if not lock_interview(db, interview_id):
                return
            interview = db.get(Interview, interview_id)
            if interview.status != InterviewStatus.IN_PROGRESS:
                return
            existing_questions = list(db.scalars(select(InterviewQuestion).where(InterviewQuestion.interview_id == interview.id)))
            occupied = {item.question_number for item in existing_questions}
            texts = [item.question_text for item in existing_questions]
            slots = iter(number for number in sorted(missing) if number not in occupied)
            for question in questions:
                if interview.language == "hi" and not re.search(r"[\u0904-\u0939]", question.question):
                    continue
                if any(_jaccard_similarity(question.question, text) > 0.8 for text in texts):
                    continue
                number = next(slots, None)
                if number is None:
                    break
                db.add(InterviewQuestion(interview_id=interview.id, question_number=number, question_text=question.question,
                                         category=question.category, difficulty=question.difficulty))
                texts.append(question.question)
            record_ai_usage(db, user_id=interview.user_id, interview_id=interview.id, request_type="question_generation", result=result)
    except (TimeoutError, ValueError, LLMProviderError):
        logger.info("Using ready interview questions after preparation failed")
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
    finally:
        preparing_questions.pop(interview_id, None)


def cancel_question_preparation(interview_id: UUID) -> None:
    if generation := preparing_questions.get(interview_id):
        generation.cancel()


def mark_complete(interview: Interview) -> None:
    interview.ended_at = datetime.now(timezone.utc)
    interview.status = InterviewStatus.COMPLETED
    interview.actual_duration_seconds = _safe_duration_seconds(interview.started_at, interview.ended_at)


async def grade_interview(interview_id: UUID) -> None:
    if interview_id in grading_interviews:
        return
    grading_interviews.add(interview_id)
    attempted = set()
    provider_available = True
    timeout = get_settings().interview_feedback_timeout_seconds
    try:
        service = get_structured_llm_service()
        while True:
            with SessionLocal() as db:
                interview = db.get(Interview, interview_id)
                if not interview:
                    return
                pending = db.execute(
                    select(Answer, InterviewQuestion).join(InterviewQuestion, Answer.question_id == InterviewQuestion.id)
                    .where(InterviewQuestion.interview_id == interview.id, Answer.skipped.is_(False),
                           ~Answer.id.in_(attempted), ~select(Feedback.id).where(Feedback.answer_id == Answer.id).exists())
                    .order_by(InterviewQuestion.question_number).limit(1)
                ).first()
                if not pending:
                    break
                answer, question = pending
                user = db.get(User, interview.user_id)
                context = interviewer_context(
                    interview, user, db, "Evaluate the candidate's answer.",
                    evaluation_turn=question.question_number, quality=answer.quality_signal,
                )

            attempted.add(answer.id)
            try:
                async with asyncio.timeout(timeout):
                    evaluation, result = await service.evaluate_answer(
                        question.question_text, answer.answer_text, context, is_code=question.category.casefold() == "coding",
                    )
            except (TimeoutError, LLMProviderError):
                provider_available = False
                logger.info("Interview grading stopped because the model was unavailable")
                break
            except ValueError:
                logger.info("An interview answer could not be graded")
                continue

            with SessionLocal() as db:
                if not lock_interview(db, interview_id):
                    return
                if db.scalar(select(Feedback.id).where(Feedback.answer_id == answer.id)):
                    continue
                db.add(Feedback(
                    answer_id=answer.id, technical_score=evaluation.technical_accuracy, communication_score=evaluation.communication,
                    relevance_score=evaluation.relevance, clarity_score=evaluation.depth, confidence_score=evaluation.problem_solving,
                    strengths=evaluation.strengths, weaknesses=evaluation.weaknesses,
                    suggestions=[evaluation.recommended_followup] if evaluation.recommended_followup else [],
                    ai_feedback=evaluation.feedback,
                ))
                record_ai_usage(db, user_id=answer.user_id, interview_id=interview_id, request_type="answer_evaluation", result=result)

        with SessionLocal() as db:
            interview = db.get(Interview, interview_id)
            completed = interview and interview.status == InterviewStatus.COMPLETED and interview.final_feedback_json is None
        if completed:
            await save_final_feedback(interview_id, provider_available=provider_available)
    finally:
        grading_interviews.discard(interview_id)


async def save_final_feedback(interview_id: UUID, *, provider_available: bool) -> None:
    with SessionLocal() as db:
        interview = db.get(Interview, interview_id)
        if not interview or interview.final_feedback_json is not None:
            return
        user = db.get(User, interview.user_id)
        context = interviewer_context(interview, user, db, "Review the completed interview.")
        answers = db.execute(
            select(Answer, InterviewQuestion, Feedback).join(InterviewQuestion, Answer.question_id == InterviewQuestion.id)
            .outerjoin(Feedback, Feedback.answer_id == Answer.id)
            .where(InterviewQuestion.interview_id == interview.id, Answer.skipped.is_(False))
            .order_by(InterviewQuestion.question_number)
        ).all()

    evaluations = [feedback for _, _, feedback in answers if feedback is not None]
    final_feedback = fallback_final_feedback(evaluations, len(answers))
    result = None
    failure = "provider_unavailable" if answers else None
    if evaluations and len(evaluations) == len(answers) and provider_available:
        evaluation_payload = json.dumps([
            {
                "question": question.question_text,
                "category": question.category,
                "answer": answer.answer_text[:2500],
                "feedback": feedback.ai_feedback,
                "scores": {
                    "technical": feedback.technical_score,
                    "communication": feedback.communication_score,
                    "relevance": feedback.relevance_score,
                    "depth": feedback.clarity_score,
                    "problem_solving": feedback.confidence_score,
                },
            }
            for answer, question, feedback in answers
        ], ensure_ascii=False)
        try:
            async with asyncio.timeout(get_settings().interview_feedback_timeout_seconds):
                final_feedback, result = await get_structured_llm_service().generate_final_feedback(context, evaluation_payload)
        except (TimeoutError, ValueError, LLMProviderError) as error:
            failure = "timeout" if isinstance(error, TimeoutError) else (
                "invalid_response" if isinstance(error, ValueError) else error.error_type
            )
            logger.info("Using answer evaluations for the final interview feedback")

    with SessionLocal() as db:
        if not lock_interview(db, interview_id):
            return
        interview = db.get(Interview, interview_id)
        if interview.final_feedback_json is not None:
            return
        interview.final_feedback_json = final_feedback.model_dump()
        interview.overall_score = final_feedback.overall_score if evaluations else None
        if result is not None:
            emit_event(db, "feedback_generated", interview=interview)
        elif failure is not None:
            emit_event(db, "feedback_failed", interview=interview, error=failure)
        if result is not None:
            record_ai_usage(db, user_id=interview.user_id, interview_id=interview.id, request_type="final_feedback", result=result)
        else:
            db.commit()


def answer_response(
    interview: Interview, answer: Answer, feedback: Feedback | None, next_question: InterviewQuestion | None,
) -> AnswerResponse:
    response = AnswerResponse.model_validate(feedback) if feedback else AnswerResponse(
        id=answer.id, answer_id=answer.id, technical_score=0, communication_score=0, relevance_score=0,
        clarity_score=0, confidence_score=0, strengths=[], weaknesses=[], suggestions=[],
        ai_feedback="The candidate skipped this question." if answer.skipped else "Answer saved. Feedback is being prepared.",
        created_at=answer.answered_at, feedback_pending=not answer.skipped,
    )
    if next_question is not None:
        response.next_question = QuestionResponse.model_validate(next_question)
    if interview.status == InterviewStatus.COMPLETED:
        response.is_complete = True
        response.feedback_url = f"/api/interviews/{interview.id}/feedback"
        response.closing_text = INTERVIEW_CLOSINGS[interview.language]
    return response


def replay_answer(interview: Interview, answer: Answer, db: Session, background_tasks: BackgroundTasks) -> AnswerResponse:
    feedback = db.scalar(select(Feedback).where(Feedback.answer_id == answer.id))
    next_question = unanswered_question(interview.id, db) if interview.status == InterviewStatus.IN_PROGRESS else None
    db.commit()
    if not feedback and not answer.skipped:
        background_tasks.add_task(grade_interview, interview.id)
    return answer_response(interview, answer, feedback, next_question)


def question_at(db: Session, interview_id: UUID, number: int) -> InterviewQuestion | None:
    return db.scalar(select(InterviewQuestion).where(
        InterviewQuestion.interview_id == interview_id, InterviewQuestion.question_number == number,
    ))


async def live_followup(
    db: Session, interview: Interview, user: User, current: InterviewQuestion, answer: str,
) -> tuple[QuestionOutput, LLMResult] | None:
    try:
        check_llm_rate_limit(user, db)
    except HTTPException:
        return None
    next_number = current.question_number + 1
    planned = question_at(db, interview.id, next_number) or ready_interview_question(interview, user, db, next_number)
    turns = db.execute(
        select(InterviewQuestion.question_text, Answer.answer_text)
        .outerjoin(Answer, (Answer.question_id == InterviewQuestion.id) & Answer.skipped.is_(False))
        .where(InterviewQuestion.interview_id == interview.id, InterviewQuestion.question_number <= current.question_number)
        .order_by(InterviewQuestion.question_number)
    ).all()
    recent_turns = [f"Q: {question[:200]}\nA: {text[:360]}" for question, text in turns if text][-2:]
    turn_history = "\n".join(recent_turns) or "[none]"
    resume = db.get(Resume, interview.resume_id) if interview.resume_id else None
    resume_details = {
        key: value for key, value in (resume.parsed_profile_json or {}).items()
        if key in {
            "skills", "programming_languages", "frameworks", "projects", "experience", "experience_years",
            "internships", "education", "certifications", "interview_questions",
        }
        and value
    } if resume and not resume.deleted_at else {}
    latest_answer = answer[:1600]
    answer_mode = "written code" if planned.category.casefold() == "coding" else "spoken answer"
    context = (
        f"Role: {interview_role(interview, user, db) or 'the target role'}\n"
        f"Interview language: {INTERVIEW_LANGUAGE_GUIDANCE[interview.language]}\n"
        f"Next question number: {next_number}\n"
        f"Latest question: {current.question_text[:600]}\n"
        f"Latest answer: {latest_answer}\n"
        f"Earlier turns:\n{turn_history}\n"
        f"Resume details: {json.dumps(resume_details, ensure_ascii=False)[:1600]}\n"
        f"Planned answer mode: {answer_mode}\n"
        f"Prepared topic: {planned.question_text[:600]}\n"
        f"Already asked: {' | '.join(text[:200] for text, _ in turns[-8:])}"
    )
    interview_type, difficulty = interview.interview_type, interview.difficulty
    # Release the interview lock during inference. The caller checks the turn again before saving.
    db.commit()
    try:
        async with asyncio.timeout(get_settings().interview_followup_timeout_seconds):
            draft, result = await get_structured_llm_service().generate_live_followup(
                context, answer=latest_answer, interview_type=interview_type, difficulty=difficulty,
            )
    except (TimeoutError, ValueError, LLMProviderError) as error:
        logger.info("Live follow-up unavailable (%s)", type(error).__name__)
        return None
    if interview.language == "hi" and not re.search(r"[\u0904-\u0939]", draft.question):
        return None
    if any(_jaccard_similarity(draft.question, text) > 0.8 for text, _ in turns):
        return None
    return draft, result


@router.post("/{interview_id}/answer", response_model=AnswerResponse)
async def submit_answer(interview_id: UUID, request: Request, payload: AnswerCreate, background_tasks: BackgroundTasks, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> AnswerResponse:
    if not lock_interview(db, interview_id, user_id=user.id):
        raise HTTPException(status_code=404, detail="Interview not found")
    interview = owned_interview(interview_id, user.id, db)
    question = db.scalar(select(InterviewQuestion).where(InterviewQuestion.id == payload.question_id, InterviewQuestion.interview_id == interview.id))
    if not question:
        raise HTTPException(status_code=409, detail="Interview question is not active")
    existing = db.scalar(select(Answer).where(Answer.question_id == question.id, Answer.user_id == user.id))
    if existing:
        return replay_answer(interview, existing, db, background_tasks)
    active = unanswered_question(interview.id, db)
    if interview.status != InterviewStatus.IN_PROGRESS or not active or active.id != question.id:
        raise HTTPException(status_code=409, detail="Interview question is not active")

    answer_text = (payload.answer_text or "").strip()
    if payload.answer_text is not None and not answer_text and not payload.skipped:
        raise HTTPException(status_code=422, detail="Please provide a substantive answer before continuing.")
    started_at = _normalize_utc_datetime(interview.started_at)
    if started_at and (datetime.now(timezone.utc) - started_at).total_seconds() >= interview.duration_target_minutes * 60:
        raise HTTPException(status_code=409, detail="Interview duration has expired")

    is_code = question.category.casefold() == "coding"
    answer_kind = "normal" if is_code else classify_answer(answer_text)
    skipped = payload.skipped or not answer_text or answer_kind == "skip"
    if not skipped and not is_code:
        normalized_answer = normalized_text(answer_text)
        if not normalized_answer or normalized_answer == normalized_text(question.question_text):
            raise HTTPException(status_code=422, detail="Please provide a substantive answer before continuing.")

    quality = "skipped" if skipped else "normal" if is_code else classify_answer_quality(answer_text)
    question_id, user_id = question.id, user.id
    next_number = question.question_number + 1
    settings = get_settings()
    limit = question_limit(interview)
    followup_answer = "" if skipped or answer_kind == "give_up" else answer_text
    followup = None
    if followup_answer and not user.is_guest and settings.llm_provider == "groq" and next_number <= limit:
        followup = await live_followup(db, interview, user, question, followup_answer)
        if not lock_interview(db, interview_id, user_id=user_id):
            raise HTTPException(status_code=404, detail="Interview not found")
        db.refresh(interview)
        existing = db.scalar(select(Answer).where(Answer.question_id == question_id, Answer.user_id == user_id))
        if existing:
            return replay_answer(interview, existing, db, background_tasks)
        active = unanswered_question(interview_id, db)
        if interview.status != InterviewStatus.IN_PROGRESS or not active or active.id != question_id:
            raise HTTPException(status_code=409, detail="Interview question is not active")

    answer = Answer(
        question_id=question_id, user_id=user_id, answer_text=answer_text or "Skipped by candidate.",
        response_duration_seconds=payload.response_duration_seconds, quality_signal=quality, skipped=skipped,
    )
    db.add(answer)
    next_question = None
    if next_number <= limit:
        next_question = question_at(db, interview_id, next_number)
        if next_question is None:
            next_question = ready_interview_question(interview, user, db, next_number)
            db.add(next_question)
    else:
        mark_complete(interview)
        emit_event(db, "interview_completed", request=request, interview=interview)

    draft, result = followup or (None, None)
    if next_question is not None and followup_answer:
        if draft and (draft.category == "Coding") == (next_question.category.casefold() == "coding"):
            next_question.question_text = draft.question
            next_question.category = draft.category
        else:
            asked = list(db.scalars(select(InterviewQuestion.question_text).where(
                InterviewQuestion.interview_id == interview_id, InterviewQuestion.question_number < next_number,
            )))
            title = interview_role(interview, user, db) if next_number == 2 else None
            if interview.language == "hi":
                role = f"{title} की भूमिका" if title else "इस भूमिका"
            else:
                role = f"the {title} role" if title else "this role"
            text = related_question(
                followup_answer, number=next_number, category=next_question.category,
                difficulty=interview.difficulty, role=role, asked=asked, language=interview.language,
            )
            if text:
                next_question.question_text = text
    if result is not None:
        record_ai_usage(db, user_id=user_id, interview_id=interview_id, request_type="live_followup", result=result)
    else:
        db.commit()
    if interview.status == InterviewStatus.COMPLETED:
        cancel_question_preparation(interview.id)
    if not skipped or interview.status == InterviewStatus.COMPLETED:
        background_tasks.add_task(grade_interview, interview.id)
    return answer_response(interview, answer, None, next_question)


def unanswered_question(interview_id: UUID, db: Session) -> InterviewQuestion | None:
    return db.scalar(
        select(InterviewQuestion)
        .where(InterviewQuestion.interview_id == interview_id, ~select(Answer.id).where(Answer.question_id == InterviewQuestion.id).exists())
        .order_by(InterviewQuestion.question_number).limit(1)
    )


@router.get("/{interview_id}/questions/current", response_model=QuestionResponse, status_code=status.HTTP_200_OK)
def current_question(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> InterviewQuestion | Response:
    interview = owned_interview(interview_id, user.id, db)
    if interview.status == InterviewStatus.COMPLETED:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    question = unanswered_question(interview_id, db)
    if not question:
        raise HTTPException(status_code=404, detail="No interview question is available")
    return question


def _normalize_utc_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _safe_duration_seconds(started_at: datetime | None, ended_at: datetime | None) -> int | None:
    start = _normalize_utc_datetime(started_at)
    end = _normalize_utc_datetime(ended_at)
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds()))


@router.post("/{interview_id}/end", response_model=InterviewResponse)
async def end_interview(interview_id: UUID, request: Request, background_tasks: BackgroundTasks, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)], abandon: bool = False) -> Interview:
    try:
        if not lock_interview(db, interview_id, user_id=user.id):
            raise HTTPException(status_code=404, detail="Interview not found")
        interview = owned_interview(interview_id, user.id, db)
        status_value = interview.status.value if hasattr(interview.status, "value") else str(interview.status)
        if status_value in {"COMPLETED", "ABANDONED", "CANCELLED"}:
            if interview.ended_at is not None and interview.started_at is not None:
                interview.actual_duration_seconds = _safe_duration_seconds(interview.started_at, interview.ended_at)
            elif interview.actual_duration_seconds is None:
                interview.actual_duration_seconds = None
            db.refresh(interview)
            db.commit()
            if interview.status == InterviewStatus.COMPLETED and interview.final_feedback_json is None:
                background_tasks.add_task(grade_interview, interview.id)
            return interview
        if interview.status not in (InterviewStatus.IN_PROGRESS, InterviewStatus.CREATED):
            raise HTTPException(status_code=409, detail="Interview is already finished")
        if abandon:
            if interview.status == InterviewStatus.IN_PROGRESS and not db.scalar(select(AnalyticsEvent.id).where(
                AnalyticsEvent.interview_id == interview.id, AnalyticsEvent.event_name == "interview_abandoned",
            ).limit(1)):
                emit_event(db, "interview_abandoned", request=request, interview=interview,
                           duration_seconds=_safe_duration_seconds(interview.started_at, datetime.now(timezone.utc)))
            db.commit()
            return interview
        mark_complete(interview)
        emit_event(db, "interview_completed", request=request, interview=interview)
        db.commit()
        cancel_question_preparation(interview.id)
        background_tasks.add_task(grade_interview, interview.id)
        return interview
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to end interview: {exc}") from exc


@router.get("/{interview_id}/feedback", response_model=list[FeedbackResponse])
def interview_feedback(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> list[Feedback]:
    owned_interview(interview_id, user.id, db)
    return list(db.scalars(select(Feedback).join(Answer, Feedback.answer_id == Answer.id).join(InterviewQuestion, Answer.question_id == InterviewQuestion.id).where(InterviewQuestion.interview_id == interview_id)))


class ProductFeedbackRequest(BaseModel):
    satisfaction: int = Field(ge=1, le=5)
    voice_quality: int | None = Field(default=None, ge=1, le=5)
    interviewer_quality: int | None = Field(default=None, ge=1, le=5)
    problems: list[Literal["microphone", "transcription", "interviewer_audio", "questions", "other"]] = Field(default_factory=list, max_length=5)
    suggestions: str | None = Field(default=None, max_length=2000)
    contact_email: EmailStr | None = None


@router.post("/{interview_id}/product-feedback", status_code=204)
def submit_product_feedback(
    interview_id: UUID, payload: ProductFeedbackRequest, request: Request,
    user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
) -> None:
    interview = owned_interview(interview_id, user.id, db)
    if interview.status != InterviewStatus.COMPLETED:
        raise HTTPException(409, "Complete the interview before sharing feedback.")
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    saved = db.scalar(insert(ProductFeedback).values(
        interview_id=interview.id, **payload.model_dump(),
    ).on_conflict_do_nothing(index_elements=[ProductFeedback.interview_id]).returning(ProductFeedback.interview_id))
    if saved:
        emit_event(db, "user_feedback_submitted", request=request, interview=interview)
    db.commit()


@router.delete("/{interview_id}", status_code=204)
def delete_interview(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    interview = owned_interview(interview_id, user.id, db)
    feedback = db.get(ProductFeedback, interview.id)
    if feedback:
        db.delete(feedback)
    db.delete(interview)
    db.commit()
