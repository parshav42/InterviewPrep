import asyncio
import json
import logging
import re
import subprocess
from threading import BoundedSemaphore
from time import perf_counter
from typing import Annotated, Literal, get_args
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.core.config import DEFAULT_INTERVIEWER_NAME, InterviewerVoice, InterviewLanguage, get_settings
from app.core.sessions import read_session, validate_origin
from app.db.database import SessionLocal, get_db
from app.db.models.domain import Interview, InterviewQuestion, InterviewStatus, Job, Resume
from app.db.models.user import User
from app.services.interview_questions import INTERVIEW_CLOSINGS
from app.services.voice_service import (
    AUDIO_FORMATS,
    INTERVIEW_VOICES,
    MAX_AUDIO_BYTES,
    MAX_AUDIO_SECONDS,
    SAMPLE_RATE,
    DeterministicTextToSpeechProvider,
    ElevenLabsTextToSpeechProvider,
    GroqTranscriptionProvider,
    InvalidVoiceAudio,
    VoskTranscription,
    WhisperUnavailable,
    decode_recording,
    get_speech_model,
    speech_model_dir,
    transcription_prompt,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)
live_transcription_slots = BoundedSemaphore(2)
WelcomePeriod = Literal["morning", "afternoon", "evening"]
LISTENING_ACKNOWLEDGMENTS = {"en": {"Mm-hmm.", "Okay."}, "hi": {"हम्म।", "ठीक है।"}}


def welcome_message(period: WelcomePeriod, interviewer_voice: InterviewerVoice | None, language: InterviewLanguage) -> str:
    name = interviewer_voice.label if interviewer_voice else DEFAULT_INTERVIEWER_NAME
    if language == "hi":
        return f"नमस्ते! मैं {name} हूँ, InterviewAI से। जवाब पूरा होने पर थोड़ा रुकें।"
    return (
        f"Good {period}! I'm {name} from InterviewAI. "
        "Pause when you're done speaking and I'll move on automatically."
    )


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    question_id: UUID | None = None
    interview_id: UUID | None = None
    language: InterviewLanguage = "en"


class InterviewerVoiceOption(BaseModel):
    interview_type: str
    key: InterviewerVoice
    name: str
    available: bool


class VoiceSettingsResponse(BaseModel):
    use_server_synthesis: bool
    use_live_transcription: bool
    recorded_transcription_available: bool
    answer_silence_ms: int
    interviewer_voices: list[InterviewerVoiceOption] | None = None
    welcome_text: str | None = None


@router.get("/settings", response_model_exclude_none=True)
def voice_settings(
    user: Annotated[User, Depends(current_user)], background_tasks: BackgroundTasks,
    period: WelcomePeriod | None = None,
    interviewer_voice: InterviewerVoice | None = None,
    language: InterviewLanguage = "en",
) -> VoiceSettingsResponse:
    settings = get_settings()
    model_dir = speech_model_dir(settings, language)
    response = VoiceSettingsResponse(
        use_server_synthesis=ElevenLabsTextToSpeechProvider(settings, interviewer_voice).available,
        use_live_transcription=model_dir.is_dir(),
        recorded_transcription_available=GroqTranscriptionProvider(settings).available,
        answer_silence_ms=settings.voice_answer_silence_ms,
    )
    if period:
        response.welcome_text = welcome_message(period, interviewer_voice, language)
        if response.use_live_transcription and response.recorded_transcription_available:
            background_tasks.add_task(warm_transcription_model, language)
    else:
        response.interviewer_voices = [
            InterviewerVoiceOption(
                interview_type=interview_type, key=voice, name=voice.label,
                available=ElevenLabsTextToSpeechProvider(settings, voice).available,
            )
            for interview_type, voice in INTERVIEW_VOICES.items()
        ]
    return response


def warm_transcription_model(language: InterviewLanguage) -> None:
    try:
        get_speech_model(speech_model_dir(get_settings(), language))
    except (OSError, RuntimeError, ValueError) as error:
        logger.warning("Voice model could not be prepared (%s)", type(error).__name__)


def cloud_speech_text(request: SynthesisRequest, user_id: UUID, db: Session) -> tuple[str, InterviewerVoice | None, InterviewLanguage] | None:
    if request.question_id:
        row = db.execute(
            select(InterviewQuestion.question_text, Interview.interviewer_voice, Interview.language)
            .join(Interview, InterviewQuestion.interview_id == Interview.id)
            .where(
                InterviewQuestion.id == request.question_id,
                Interview.user_id == user_id,
                Interview.status == InterviewStatus.IN_PROGRESS,
            )
        ).one_or_none()
        if not row or not row.question_text:
            return None
        question = row.question_text
        voice = InterviewerVoice(row.interviewer_voice) if row.interviewer_voice else None
        clean_question = re.sub(r"^Hi [^,\r\n]+, welcome\. ", "", question, count=1)
        allowed_phrases = {question, clean_question}
        allowed_phrases.update(f"{welcome_message(period, voice, row.language)} {clean_question}" for period in get_args(WelcomePeriod))
        return (request.text, voice, row.language) if request.text in allowed_phrases else None
    if request.interview_id:
        if request.text not in INTERVIEW_CLOSINGS.values() and not any(request.text in cues for cues in LISTENING_ACKNOWLEDGMENTS.values()):
            return None
        interview = db.execute(
            select(Interview.interviewer_voice, Interview.language, Interview.status).where(
                Interview.id == request.interview_id,
                Interview.user_id == user_id,
            )
        ).one_or_none()
        if interview:
            voice = InterviewerVoice(interview.interviewer_voice) if interview.interviewer_voice else None
            if (
                interview.status == InterviewStatus.IN_PROGRESS and request.text in LISTENING_ACKNOWLEDGMENTS[interview.language]
                or interview.status == InterviewStatus.COMPLETED and request.text == INTERVIEW_CLOSINGS[interview.language]
            ):
                return request.text, voice, interview.language
    return None


def interview_transcription_context(
    db: Session, user: User, interview_id: UUID | None, language: InterviewLanguage,
) -> tuple[InterviewLanguage, str]:
    context = []
    if interview_id is not None:
        interview = db.scalar(select(Interview).where(Interview.id == interview_id, Interview.user_id == user.id))
        if interview is None:
            raise HTTPException(status_code=404, detail="Interview not found.")
        language = interview.language
        job = db.get(Job, interview.job_id) if interview.job_id else None
        resume = db.get(Resume, interview.resume_id) if interview.resume_id else None
        if job:
            context.append(job.title)
        elif user.target_role:
            context.append(user.target_role)
        profile = resume.parsed_profile_json if resume and not resume.deleted_at else {}
        analysis = job.parsed_analysis_json if job else {}
        for data, fields in (
            (profile, ("skills", "programming_languages", "frameworks")),
            (analysis, ("required_skills", "preferred_skills", "technical_topics")),
        ):
            for field in fields:
                entries = (data or {}).get(field)
                if isinstance(entries, list):
                    context.extend(item[:100] for item in entries[:40] if isinstance(item, str))
    return language, transcription_prompt(language, tuple(context))


@router.post("/transcribe")
async def transcribe(
    request: Request,
    user: Annotated[User, Depends(current_user)],
    db: Annotated[Session, Depends(get_db)],
    audio: Annotated[UploadFile, File()],
    language: Annotated[InterviewLanguage, Form()] = "en",
    interview_id: Annotated[UUID | None, Form()] = None,
) -> dict[str, str | bool]:
    started = perf_counter()
    provider = GroqTranscriptionProvider(get_settings(), request.app.state.transcription_client)
    status, error_category = 200, None
    audio_bytes, audio_seconds = 0, None
    audio_format = AUDIO_FORMATS.get((audio.content_type or "").split(";", 1)[0].strip().lower())
    try:
        if audio_format is None:
            raise HTTPException(status_code=415, detail="This browser's audio format is unsupported.")
        language, prompt = interview_transcription_context(db, user, interview_id, language)
        db.rollback()
        recording = await audio.read(MAX_AUDIO_BYTES + 1)
        audio_bytes = len(recording)
        if audio_bytes > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="This recording is too large. Try a shorter answer.")
        if not recording:
            raise HTTPException(status_code=422, detail="No audio was recorded. Please try again.")
        if not provider.available:
            raise WhisperUnavailable("not_configured")
        pcm = await run_in_threadpool(decode_recording, recording, audio_format)
        audio_seconds = round(len(pcm) / (SAMPLE_RATE * 2), 2)
        result = await provider.transcribe_pcm(pcm, language, prompt=prompt)
        return {"text": result.text, "needs_review": result.needs_review}
    except InvalidVoiceAudio as exc:
        status, error_category = 422, type(exc).__name__
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    except WhisperUnavailable as exc:
        error_category = exc.category
        status = 429 if exc.status == 429 else 504 if exc.category == "timeout" else 503
        headers = {"Retry-After": exc.retry_after} if status == 429 and exc.retry_after else None
        raise HTTPException(status_code=status, detail="Whisper is temporarily unavailable. Retry transcription or type your answer.", headers=headers) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        status, error_category = 503, type(exc).__name__
        raise HTTPException(status_code=status, detail="Could not process the recording. Please retry.") from exc
    except asyncio.CancelledError:
        status, error_category = 499, "cancelled"
        raise
    except HTTPException as exc:
        status, error_category = exc.status_code, {
            404: "interview_not_found", 413: "audio_too_large", 415: "unsupported_audio", 422: "empty_audio",
        }.get(exc.status_code, "request_error")
        raise
    finally:
        logger.info("voice_transcription %s", json.dumps({
            **provider.health(), "language": language, "audio_format": audio_format, "audio_bytes": audio_bytes,
            "audio_seconds": audio_seconds, "status": status, "error_category": error_category,
            "latency_ms": round((perf_counter() - started) * 1000),
        }))


def authorize_live_transcription(websocket: WebSocket) -> None:
    if not websocket.headers.get("origin"):
        raise HTTPException(403, "Request origin is not allowed")
    # Apply the same origin and session checks as the authenticated HTTP routes.
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    request = Request({**websocket.scope, "type": "http", "scheme": scheme, "method": "GET"})
    validate_origin(request)
    with SessionLocal() as db:
        read_session(request, db)


@router.websocket("/transcribe/live")
async def transcribe_live(websocket: WebSocket, language: InterviewLanguage = "en") -> None:
    try:
        await run_in_threadpool(authorize_live_transcription, websocket)
    except HTTPException:
        await websocket.close(code=1008)
        return
    if not live_transcription_slots.acquire(blocking=False):
        await websocket.close(code=1013)
        return
    try:
        await websocket.accept()
        async with asyncio.timeout(MAX_AUDIO_SECONDS + 30):
            transcription = await run_in_threadpool(VoskTranscription, language)
            total_bytes = 0
            next_progress = SAMPLE_RATE  # Half a second of 16-bit mono PCM.
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") == "finish":
                    text = await run_in_threadpool(transcription.finish)
                    await websocket.send_json({"text": text, "confidence": transcription.confidence})
                    await websocket.close()
                    return
                pcm = message.get("bytes") or b""
                total_bytes += len(pcm)
                if not pcm or len(pcm) % 2 or len(pcm) > 8000 or total_bytes > MAX_AUDIO_SECONDS * SAMPLE_RATE * 2:
                    await websocket.close(code=1008)
                    return
                send_progress = total_bytes >= next_progress
                preview = await run_in_threadpool(transcription.accept, pcm, preview=send_progress)
                if send_progress:
                    await websocket.send_json({"processed_bytes": total_bytes, "partial_text": preview})
                    next_progress += SAMPLE_RATE
    except WebSocketDisconnect:
        return
    except (TimeoutError, RuntimeError, OSError) as error:
        logger.warning("Live transcription unavailable: %s", type(error).__name__)
        await websocket.close(code=1013)
    finally:
        live_transcription_slots.release()


@router.post("/synthesize")
async def synthesize(
    user: Annotated[User, Depends(current_user)],
    db: Annotated[Session, Depends(get_db)],
    request: SynthesisRequest | None = None,
    text: Annotated[str | None, Query(min_length=1, max_length=5000)] = None,
) -> Response:
    question = request.text if request else text
    if not question or not question.strip():
        raise HTTPException(status_code=422, detail="Question text is required.")
    settings = get_settings()
    language = request.language if request else "en"
    cloud_speech = cloud_speech_text(request, user.id, db) if request else None
    db.rollback()
    if cloud_speech:
        cloud_text, interviewer_voice, language = cloud_speech
        provider = ElevenLabsTextToSpeechProvider(settings, interviewer_voice)
        if provider.available:
            try:
                audio = await provider.generate_speech(cloud_text, language)
            except httpx.HTTPStatusError as exc:
                logger.warning("ElevenLabs audio for %s failed with status %s", interviewer_voice or "default", exc.response.status_code)
            except (TimeoutError, httpx.HTTPError, RuntimeError) as exc:
                logger.warning("ElevenLabs audio for %s failed: %s", interviewer_voice or "default", type(exc).__name__)
            else:
                return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
    try:
        audio = await run_in_threadpool(DeterministicTextToSpeechProvider().generate_speech, question, language)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server question audio failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not generate question audio.") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
