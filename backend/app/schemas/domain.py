from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer, field_validator

from app.core.config import DEFAULT_INTERVIEWER_NAME, InterviewerVoice, InterviewLanguage
from app.db.models.domain import InterviewStatus


class ResumeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    original_filename: str
    file_type: str
    file_size: int
    parsed_profile_json: dict = Field(default_factory=dict)
    extracted_text_preview: str = ""
    parsed: dict = Field(default_factory=dict)
    warning: str | None = None
    uploaded_at: datetime

    @field_serializer("parsed_profile_json", "parsed")
    def public_profile(self, profile: dict) -> dict:
        return {key: value for key, value in profile.items() if key != "interview_questions"}


class ResumeDetail(ResumeResponse):
    extracted_text: str


class JobCreate(BaseModel):
    title: str = Field(max_length=180)
    company_name: str | None = Field(default=None, max_length=180)
    job_description: str = Field(default="", max_length=30000)


class JobResponse(JobCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    created_at: datetime
    parsed_analysis_json: dict


class InterviewCreate(BaseModel):
    language: InterviewLanguage = "en"
    resume_id: UUID | None = None
    job_id: UUID | None = None
    job_description: str = Field(default="", max_length=30000)
    interview_type: str = Field(min_length=2, max_length=50)
    difficulty: str = Field(min_length=2, max_length=30)
    duration_target_minutes: int = Field(ge=5, le=120)


class InterviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    resume_id: UUID | None
    job_id: UUID | None
    interview_type: str
    difficulty: str
    interviewer_voice: InterviewerVoice | None = None
    language: InterviewLanguage = "en"
    duration_target_minutes: int
    status: InterviewStatus
    started_at: datetime | None
    ended_at: datetime | None
    actual_duration_seconds: int | None
    overall_score: float | None
    final_feedback_json: dict | None
    created_at: datetime

    @computed_field
    @property
    def interviewer_name(self) -> str:
        return self.interviewer_voice.label if self.interviewer_voice else DEFAULT_INTERVIEWER_NAME

    @computed_field
    @property
    def expires_at(self) -> datetime | None:
        if self.started_at is None:
            return None
        started_at = self.started_at if self.started_at.tzinfo else self.started_at.replace(tzinfo=timezone.utc)
        return started_at + timedelta(minutes=self.duration_target_minutes)


class InterviewHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    interview_type: str
    difficulty: str
    duration_target_minutes: int
    started_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    score: float | None
    created_at: datetime


class AnswerCreate(BaseModel):
    question_id: UUID
    answer_text: str | None = Field(default=None, max_length=30000)
    response_duration_seconds: int | None = Field(default=None, ge=0, le=3600)
    skipped: bool = False


class FeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    answer_id: UUID
    technical_score: float
    communication_score: float
    relevance_score: float
    clarity_score: float
    confidence_score: float
    strengths: list
    weaknesses: list
    suggestions: list
    ai_feedback: str
    created_at: datetime


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    question_number: int
    question_text: str
    category: str
    difficulty: str

    @computed_field
    @property
    def answer_mode(self) -> Literal["speech", "code"]:
        return "code" if self.category.casefold() == "coding" else "speech"


class InterviewSessionResponse(InterviewResponse):
    current_question: QuestionResponse | None = None
    product_feedback_submitted: bool = False


class AnswerResponse(FeedbackResponse):
    feedback_pending: bool = False
    next_question: QuestionResponse | None = None
    is_complete: bool = False
    feedback_url: str | None = None
    closing_text: str | None = None
