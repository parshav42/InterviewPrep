from datetime import datetime, timezone
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.db.database import get_db
from app.db.models.domain import Answer, Credit, Feedback, Interview, InterviewQuestion, InterviewStatus, Job, Resume
from app.db.models.user import User
from app.schemas.domain import AnswerCreate, AnswerResponse, FeedbackResponse, InterviewCreate, InterviewResponse, QuestionResponse
from app.schemas.ai import FinalFeedback
from app.services.llm.base import LLMResult
from app.services.llm.factory import get_structured_llm_service
from app.services.llm.interview_prompts import interview_format
from app.services.llm.qwen_provider import LLMProviderError
from app.services.usage_service import record_ai_usage
from app.middleware.llm_rate_limit import check_llm_rate_limit
from app.core.config import get_settings
from app.services.credit_service import debit_interviews

router = APIRouter(prefix="/api/interviews", tags=["interviews"])


def normalized_text(value: str) -> str:
    return " ".join("".join(character.lower() if character.isalnum() else " " for character in value).split())


def owned_interview(interview_id: UUID, user_id: UUID, db: Session) -> Interview:
    interview = db.scalar(select(Interview).where(Interview.id == interview_id, Interview.user_id == user_id))
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    return interview


def fallback_final_feedback(evaluations: list[tuple[Feedback, Answer, InterviewQuestion]] | None) -> FinalFeedback:
    if evaluations:
        score_values = []
        for feedback, _, _ in evaluations:
            values = [feedback.technical_score, feedback.communication_score, feedback.relevance_score, feedback.clarity_score, feedback.confidence_score]
            score_values.append(sum(values) / len(values))
        overall_score = round(sum(score_values) / len(score_values), 1)
        summary = "Final feedback could not be generated because the analysis service was unavailable. The results below reflect the answer evaluations captured during the interview."
    else:
        overall_score = 0.0
        summary = "No answers were submitted for feedback."
    return FinalFeedback(overall_score=overall_score, summary=summary, strengths=[], weaknesses=[], recommended_practice=[])


def classify_answer(text: str) -> str:
    cleaned = " ".join(str(text or "").strip().split())
    normalized = cleaned.lower()
    if not cleaned:
        return "empty"
    skip_tokens = ("next question", "next", "skip", "move on", "pass", "can we move on")
    give_up_tokens = ("i don't know", "i do not know", "dont know", "don't know", "no idea", "not sure", "idk", "don't remember", "do not remember")
    if any(token in normalized for token in skip_tokens):
        return "skip"
    if len(cleaned.split()) < 5 and any(token in normalized for token in give_up_tokens):
        return "give_up"
    if len(cleaned.split()) < 5:
        return "short"
    if any(token in normalized for token in give_up_tokens):
        return "give_up"
    return "normal"


def classify_answer_quality(answer_text: str) -> str:
    cleaned = " ".join(str(answer_text or "").strip().split())
    normalized = cleaned.lower()
    if not cleaned:
        return "vague"
    filler_patterns = ("i don't know", "i do not know", "not sure", "no idea", "unsure", "can't answer", "cannot answer")
    if any(pattern in normalized for pattern in filler_patterns):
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


def repeats_question(interview: Interview, db: Session, question: str) -> bool:
    previous_questions = db.scalars(
        select(InterviewQuestion.question_text).where(InterviewQuestion.interview_id == interview.id)
    )
    return any(_jaccard_similarity(question, previous) > 0.8 for previous in previous_questions)


OPENING_FALLBACKS = {
    "technical": ("Technical", "Could you explain a technical decision you made on a project relevant to {role}?"),
    "hr": ("HR", "What draws you to work in {role}?"),
    "behavioral": ("Behavioral", "Tell me about a time you took ownership of a difficult piece of work relevant to {role}. What did you do?"),
    "mixed": ("Technical", "Could you describe a project from your resume that shows how you would approach work in {role}?"),
}
FOLLOWUP_FALLBACKS = {
    "technical": ("Technical", "How would you improve the reliability of a tool or system you have worked on?"),
    "hr": ("HR", "What kind of team environment helps you do your best work?"),
    "behavioral": ("Behavioral", "Tell me about a disagreement at work. How did you handle it?"),
    "mixed": ("Behavioral", "Tell me about a time you adapted your approach after receiving feedback."),
}


async def prepare_question(
    interview: Interview, user: User, db: Session, number: int, instruction: str,
) -> tuple[InterviewQuestion, LLMResult | None]:
    result = None
    question = ""
    category = ""
    try:
        generated, result = await get_structured_llm_service().generate_question(
            interviewer_context(interview, user, db, instruction),
            interview_type=interview.interview_type, difficulty=interview.difficulty,
        )
        if not repeats_question(interview, db, generated.question):
            question, category = generated.question, generated.category
    except (ValueError, LLMProviderError):
        pass
    if not question:
        format_name = interview_format(interview.interview_type)
        category, question = (OPENING_FALLBACKS if number == 1 else FOLLOWUP_FALLBACKS)[format_name]
        if number == 1:
            job = db.get(Job, interview.job_id) if interview.job_id else None
            role = f"the {job.title} role" if job else "this role"
            question = question.format(role=role)
        elif repeats_question(interview, db, question):
            question = "What experience has best prepared you for the kind of work you want to do next?"
    if number == 1:
        first_name = user.full_name.strip().split(maxsplit=1)
        question = f"Hi {first_name[0] if first_name else 'there'}, welcome. {question}"
    return InterviewQuestion(
        interview_id=interview.id, question_number=number, question_text=question,
        category=category, difficulty=interview.difficulty,
    ), result


def interviewer_context(interview: Interview, user: User, db: Session, instruction: str) -> str:
    resume = db.get(Resume, interview.resume_id) if interview.resume_id else None
    profile = {
        key: value for key, value in resume.parsed_profile_json.items()
        if key not in {"resume_improvements", "resume_review_status"}
    } if resume and not resume.deleted_at else {}
    resume_text = resume.extracted_text[:8000] if resume and not resume.deleted_at and not profile.get("interview_questions") else ""
    job = db.get(Job, interview.job_id) if interview.job_id else None
    history = []
    questions = db.scalars(select(InterviewQuestion).where(InterviewQuestion.interview_id == interview.id).order_by(InterviewQuestion.question_number)).all()
    last_quality = "none"
    for item in questions:
        answer = db.scalar(select(Answer).where(Answer.question_id == item.id).order_by(Answer.answered_at.desc()))
        history.append(f"Q{item.question_number} ({item.category}): {item.question_text}\nA{item.question_number}: {answer.answer_text if answer else '[not answered]'}")
        if answer and answer.quality_signal:
            last_quality = answer.quality_signal
    return (
        f"Candidate name: {user.full_name}\n"
        f"Role: {job.title if job else 'Target role'}\n"
        f"Interview type: {interview.interview_type}\n"
        f"Difficulty: {interview.difficulty}\n"
        f"Current question number: {len(questions) + 1}\n"
        f"Maximum questions: {get_settings().max_interview_questions}\n"
        f"Last answer quality: {last_quality}\n"
        f"Instruction: {instruction}\n"
        f"Resume summary (includes optional topic ideas): {profile}\n"
        f"Job description: {(job.job_description if job else '')[:8000]}\n"
        f"Job analysis: {(job.parsed_analysis_json if job else {})}\n"
        f"Previous questions and answers:\n{'\n'.join(history) or '[none]'}\n"
        f"Resume text for extra context: {resume_text}"
    )


@router.post("", response_model=InterviewResponse, status_code=201)
def create_interview(payload: InterviewCreate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> Interview:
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
    interview = Interview(user_id=user.id, **interview_fields)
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


@router.get("/{interview_id}", response_model=InterviewResponse)
def get_interview(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> Interview:
    return owned_interview(interview_id, user.id, db)


@router.post("/{interview_id}/start", response_model=InterviewResponse, dependencies=[Depends(check_llm_rate_limit)])
async def start_interview(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> Interview:
    interview = owned_interview(interview_id, user.id, db)
    if interview.status not in (InterviewStatus.CREATED, InterviewStatus.IN_PROGRESS):
        raise HTTPException(status_code=409, detail="Interview cannot be started")
    existing_question = db.scalar(select(InterviewQuestion.id).where(InterviewQuestion.interview_id == interview.id).limit(1))
    if existing_question and interview.status == InterviewStatus.IN_PROGRESS:
        return interview
    no_credits = JSONResponse(
        status_code=402,
        content={"detail": "no_credits", "message": "You've used all your interviews. Buy more to continue."},
    )
    question = None
    result = None
    if not existing_question:
        if db.scalar(select(Credit.balance_minutes).where(Credit.user_id == user.id)) == 0:
            return no_credits
        question, result = await prepare_question(
            interview, user, db, 1, "Greet the candidate and ask the first question for this interview format.",
        )

    # Start and charge in the same transaction. Lock the row only after obtaining the opening question.
    claimed = db.execute(
        update(Interview)
        .where(Interview.id == interview.id, Interview.status == interview.status, Interview.started_at == interview.started_at)
        .values(status=InterviewStatus.IN_PROGRESS, started_at=datetime.now(timezone.utc))
    )
    if not claimed.rowcount:
        db.refresh(interview)
        if interview.status == InterviewStatus.IN_PROGRESS:
            return interview
        raise HTTPException(status_code=409, detail="Interview cannot be started")
    try:
        debit_interviews(db, user.id, 1, str(interview.id))
    except HTTPException as exc:
        if exc.status_code == status.HTTP_402_PAYMENT_REQUIRED:
            db.rollback()
            return no_credits
        raise
    if question is not None:
        db.add(question)
    if result is not None:
        record_ai_usage(db, user_id=user.id, interview_id=interview.id, request_type="question_generation", result=result)
    else:
        db.commit()
    db.refresh(interview)
    return interview


async def complete_interview(interview: Interview, user: User, db: Session) -> LLMResult | None:
    evaluations = db.execute(
        select(Feedback, Answer, InterviewQuestion)
        .join(Answer, Feedback.answer_id == Answer.id)
        .join(InterviewQuestion, Answer.question_id == InterviewQuestion.id)
        .where(InterviewQuestion.interview_id == interview.id)
        .order_by(InterviewQuestion.question_number)
    ).all()
    result = None
    final_feedback = fallback_final_feedback(evaluations)
    if evaluations:
        evaluation_payload = json.dumps([
            {
                "question": question.question_text,
                "category": question.category,
                "answer": answer.answer_text,
                "feedback": feedback.ai_feedback,
                "scores": {
                    "technical": feedback.technical_score,
                    "communication": feedback.communication_score,
                    "relevance": feedback.relevance_score,
                    "clarity": feedback.clarity_score,
                    "confidence": feedback.confidence_score,
                },
            }
            for feedback, answer, question in evaluations
        ])
        try:
            final_feedback, result = await get_structured_llm_service().generate_final_feedback(
                interviewer_context(interview, user, db, "Review the completed interview."), evaluation_payload,
            )
        except (ValueError, LLMProviderError):
            pass
    interview.ended_at = datetime.now(timezone.utc)
    interview.status = InterviewStatus.COMPLETED
    interview.final_feedback_json = final_feedback.model_dump()
    interview.overall_score = final_feedback.overall_score
    interview.actual_duration_seconds = _safe_duration_seconds(interview.started_at, interview.ended_at)
    return result


def answer_response(
    interview: Interview, answer: Answer, feedback: Feedback | None, next_question: InterviewQuestion | None,
) -> AnswerResponse:
    response = AnswerResponse.model_validate(feedback) if feedback else AnswerResponse(
        id=answer.id, answer_id=answer.id, technical_score=0, communication_score=0, relevance_score=0,
        clarity_score=0, confidence_score=0, strengths=[], weaknesses=[], suggestions=[],
        ai_feedback="The candidate skipped this question.", created_at=answer.answered_at,
    )
    if next_question is not None:
        response.next_question = QuestionResponse.model_validate(next_question)
    if interview.status == InterviewStatus.COMPLETED:
        response.is_complete = True
        response.feedback_url = f"/api/interviews/{interview.id}/feedback"
        response.closing_text = "That wraps up our interview. Thank you for your time. You'll see your feedback shortly."
    return response


@router.post("/{interview_id}/answer", response_model=AnswerResponse, dependencies=[Depends(check_llm_rate_limit)])
async def submit_answer(interview_id: UUID, payload: AnswerCreate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> AnswerResponse:
    interview = owned_interview(interview_id, user.id, db)
    question = db.scalar(select(InterviewQuestion).where(InterviewQuestion.id == payload.question_id, InterviewQuestion.interview_id == interview.id))
    if not question:
        raise HTTPException(status_code=409, detail="Interview question is not active")
    existing = db.scalar(select(Answer).where(Answer.question_id == question.id, Answer.user_id == user.id))
    if existing:
        feedback = db.scalar(select(Feedback).where(Feedback.answer_id == existing.id))
        next_question = unanswered_question(interview.id, db) if interview.status == InterviewStatus.IN_PROGRESS else None
        return answer_response(interview, existing, feedback, next_question)
    if interview.status != InterviewStatus.IN_PROGRESS:
        raise HTTPException(status_code=409, detail="Interview question is not active")

    answer_text = (payload.answer_text or "").strip()
    if payload.answer_text is not None and not answer_text and not payload.skipped:
        raise HTTPException(status_code=422, detail="Please provide a substantive answer before continuing.")
    started_at = _normalize_utc_datetime(interview.started_at)
    if started_at and (datetime.now(timezone.utc) - started_at).total_seconds() >= interview.duration_target_minutes * 60:
        raise HTTPException(status_code=409, detail="Interview duration has expired")

    is_code = question.category.casefold() == "coding"
    skipped = payload.skipped or not answer_text or (not is_code and classify_answer(answer_text) == "skip")
    result = None
    evaluation = None
    if not skipped:
        if not is_code and normalized_text(answer_text) == normalized_text(question.question_text):
            raise HTTPException(status_code=422, detail="Please provide a substantive answer before continuing.")
        try:
            evaluation, result = await get_structured_llm_service().evaluate_answer(
                question.question_text, answer_text,
                interviewer_context(interview, user, db, "Evaluate the candidate's answer."), is_code=is_code,
            )
        except (ValueError, LLMProviderError) as exc:
            raise HTTPException(status_code=502, detail="Answer evaluation is temporarily unavailable") from exc

    quality = "skipped" if skipped else "normal" if is_code else classify_answer_quality(answer_text)
    answer = Answer(
        question_id=question.id, user_id=user.id, answer_text=answer_text or "Skipped by candidate.",
        response_duration_seconds=payload.response_duration_seconds, quality_signal=quality, skipped=skipped,
    )
    db.add(answer)
    db.flush()
    feedback = None
    if evaluation is not None:
        feedback = Feedback(
            answer_id=answer.id, technical_score=evaluation.technical_accuracy, communication_score=evaluation.communication,
            relevance_score=evaluation.relevance, clarity_score=evaluation.depth, confidence_score=evaluation.problem_solving,
            strengths=evaluation.strengths, weaknesses=evaluation.weaknesses,
            suggestions=[evaluation.recommended_followup] if evaluation.recommended_followup else [],
            ai_feedback=evaluation.feedback,
        )
        db.add(feedback)
        db.flush()

    next_number = question.question_number + 1
    next_question = None
    followup_result = None
    final_result = None
    if next_number <= get_settings().max_interview_questions:
        instruction = (
            "The candidate skipped. Move to a different question in the selected format."
            if skipped else "Briefly acknowledge the previous answer when useful, then ask the next question."
        )
        next_question, followup_result = await prepare_question(interview, user, db, next_number, instruction)
        db.add(next_question)
    else:
        final_result = await complete_interview(interview, user, db)

    db.commit()
    for request_type, usage in (
        ("answer_evaluation", result), ("followup_generation", followup_result), ("final_feedback", final_result),
    ):
        if usage is not None:
            record_ai_usage(db, user_id=user.id, interview_id=interview.id, request_type=request_type, result=usage)
    return answer_response(interview, answer, feedback, next_question)


def unanswered_question(interview_id: UUID, db: Session) -> InterviewQuestion | None:
    return db.scalar(
        select(InterviewQuestion)
        .where(InterviewQuestion.interview_id == interview_id, ~select(Answer.id).where(Answer.question_id == InterviewQuestion.id).exists())
        .order_by(InterviewQuestion.question_number.desc()).limit(1)
    )


@router.get("/{interview_id}/questions/current", response_model=QuestionResponse, status_code=status.HTTP_200_OK)
def current_question(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> InterviewQuestion | Response:
    interview = owned_interview(interview_id, user.id, db)
    question = unanswered_question(interview_id, db)
    if not question:
        if interview.status == InterviewStatus.COMPLETED:
            return Response(status_code=status.HTTP_204_NO_CONTENT)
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
async def end_interview(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)], abandon: bool = False) -> Interview:
    try:
        interview = owned_interview(interview_id, user.id, db)
        status_value = interview.status.value if hasattr(interview.status, "value") else str(interview.status)
        if status_value in {"COMPLETED", "ABANDONED", "CANCELLED"}:
            if interview.ended_at is not None and interview.started_at is not None:
                interview.actual_duration_seconds = _safe_duration_seconds(interview.started_at, interview.ended_at)
            elif interview.actual_duration_seconds is None:
                interview.actual_duration_seconds = None
            db.refresh(interview)
            return interview
        if interview.status not in (InterviewStatus.IN_PROGRESS, InterviewStatus.CREATED):
            raise HTTPException(status_code=409, detail="Interview is already finished")
        if abandon:
            interview.status = InterviewStatus.IN_PROGRESS
            interview.ended_at = None
            db.commit()
            db.refresh(interview)
            return interview
        final_result = await complete_interview(interview, user, db)
        if final_result is not None:
            record_ai_usage(db, user_id=user.id, interview_id=interview.id, request_type="final_feedback", result=final_result)
        else:
            db.commit()
        db.refresh(interview)
        return interview
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to end interview: {exc}") from exc


@router.get("/{interview_id}/feedback", response_model=list[FeedbackResponse])
def interview_feedback(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> list[Feedback]:
    owned_interview(interview_id, user.id, db)
    return list(db.scalars(select(Feedback).join(Answer, Feedback.answer_id == Answer.id).join(InterviewQuestion, Answer.question_id == InterviewQuestion.id).where(InterviewQuestion.interview_id == interview_id)))


@router.delete("/{interview_id}", status_code=204)
def delete_interview(interview_id: UUID, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    interview = owned_interview(interview_id, user.id, db)
    db.delete(interview)
    db.commit()
