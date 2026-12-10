import asyncio
import logging
import re
import subprocess
from threading import BoundedSemaphore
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
from app.core.config import DEFAULT_INTERVIEWER_NAME, InterviewerVoice, get_settings
from app.core.sessions import read_session, validate_origin
from app.db.database import SessionLocal, get_db
from app.db.models.domain import Interview, InterviewQuestion, InterviewStatus
from app.db.models.user import User
from app.services.interview_questions import INTERVIEW_CLOSING_TEXT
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
    VoskSpeechProvider,
    VoskTranscription,
    get_speech_model,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)
live_transcription_slots = BoundedSemaphore(2)
WelcomePeriod = Literal["morning", "afternoon", "evening"]
LISTENING_ACKNOWLEDGMENTS = {"Mm-hmm.", "Okay."}


def welcome_message(period: WelcomePeriod, interviewer_voice: InterviewerVoice | None) -> str:
    name = interviewer_voice.label if interviewer_voice else DEFAULT_INTERVIEWER_NAME
    return (
        f"Good {period}! I'm {name} from InterviewAI. "
        "Pause when you're done speaking and I'll move on automatically."
    )


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    question_id: UUID | None = None
    interview_id: UUID | None = None


class InterviewerVoiceOption(BaseModel):
    interview_type: str
    key: InterviewerVoice
    name: str
    available: bool


class VoiceSettingsResponse(BaseModel):
    use_server_synthesis: bool
    use_live_transcription: bool
    interviewer_voices: list[InterviewerVoiceOption] | None = None
    welcome_text: str | None = None


@router.get("/settings", response_model_exclude_none=True)
def voice_settings(
    user: Annotated[User, Depends(current_user)], background_tasks: BackgroundTasks,
    period: WelcomePeriod | None = None,
    interviewer_voice: InterviewerVoice | None = None,
) -> VoiceSettingsResponse:
    settings = get_settings()
    response = VoiceSettingsResponse(
        use_server_synthesis=ElevenLabsTextToSpeechProvider(settings, interviewer_voice).available,
        use_live_transcription=not GroqTranscriptionProvider(settings).available,
    )
    if period:
        response.welcome_text = welcome_message(period, interviewer_voice)
        if settings.vosk_model_dir.is_dir():
            background_tasks.add_task(warm_transcription_model)
    else:
        response.interviewer_voices = [
            InterviewerVoiceOption(
                interview_type=interview_type, key=voice, name=voice.label,
                available=ElevenLabsTextToSpeechProvider(settings, voice).available,
            )
            for interview_type, voice in INTERVIEW_VOICES.items()
        ]
    return response


def warm_transcription_model() -> None:
    try:
        get_speech_model(get_settings().vosk_model_dir)
    except (OSError, RuntimeError, ValueError) as error:
        logger.warning("Voice model could not be prepared (%s)", type(error).__name__)


def cloud_speech_text(request: SynthesisRequest, user_id: UUID, db: Session) -> tuple[str, InterviewerVoice | None] | None:
    if request.question_id:
        row = db.execute(
            select(InterviewQuestion.question_text, Interview.interviewer_voice)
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
        allowed_phrases.update(f"{welcome_message(period, voice)} {clean_question}" for period in get_args(WelcomePeriod))
        return (request.text, voice) if request.text in allowed_phrases else None
    if request.interview_id:
        if request.text in LISTENING_ACKNOWLEDGMENTS:
            status = InterviewStatus.IN_PROGRESS
        elif request.text == INTERVIEW_CLOSING_TEXT:
            status = InterviewStatus.COMPLETED
        else:
            return None
        interview = db.execute(
            select(Interview.interviewer_voice).where(
                Interview.id == request.interview_id,
                Interview.user_id == user_id,
                Interview.status == status,
            )
        ).one_or_none()
        if interview:
            voice = InterviewerVoice(interview.interviewer_voice) if interview.interviewer_voice else None
            return request.text, voice
    return None


@router.post("/transcribe")
async def transcribe(
    user: Annotated[User, Depends(current_user)],
    audio: Annotated[UploadFile, File()],
    speech_start_ms: Annotated[int, Form(ge=0, le=MAX_AUDIO_SECONDS * 1000)] = 0,
) -> dict[str, str]:
    content_type = (audio.content_type or "").split(";", 1)[0].strip().lower()
    if content_type not in AUDIO_FORMATS:
        raise HTTPException(status_code=415, detail="This browser's audio format is unsupported.")
    recording = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(recording) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="This recording is too large. Try a shorter answer.")
    if not recording:
        raise HTTPException(status_code=422, detail="No audio was recorded. Please try again.")
    try:
        provider = GroqTranscriptionProvider(get_settings())
        if provider.available:
            pcm = await run_in_threadpool(VoskSpeechProvider.decode_audio, recording, AUDIO_FORMATS[content_type], speech_start_ms)
            try:
                return {"text": await provider.transcribe_pcm(pcm)}
            except httpx.HTTPStatusError as error:
                logger.warning("Groq transcription failed with status %s", error.response.status_code)
            except (TimeoutError, httpx.HTTPError, ValueError) as error:
                logger.warning("Groq transcription failed: %s", type(error).__name__)
        text = await run_in_threadpool(VoskSpeechProvider().transcribe_audio, recording, content_type, speech_start_ms)
    except InvalidVoiceAudio as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server transcription failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not transcribe your recording. Please retry.") from exc
    return {"text": text}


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
async def transcribe_live(websocket: WebSocket) -> None:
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
            transcription = await run_in_threadpool(VoskTranscription)
            total_bytes = 0
            next_progress = SAMPLE_RATE  # Half a second of 16-bit mono PCM.
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") == "finish":
                    text = await run_in_threadpool(transcription.finish)
                    await websocket.send_json({"text": text})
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
    cloud_speech = cloud_speech_text(request, user.id, db) if settings.elevenlabs_api_key and request else None
    if cloud_speech:
        cloud_text, interviewer_voice = cloud_speech
        provider = ElevenLabsTextToSpeechProvider(settings, interviewer_voice)
        if provider.available:
            try:
                audio = await provider.generate_speech(cloud_text)
            except httpx.HTTPStatusError as exc:
                logger.warning("ElevenLabs audio for %s failed with status %s", interviewer_voice or "default", exc.response.status_code)
            except (TimeoutError, httpx.HTTPError, RuntimeError) as exc:
                logger.warning("ElevenLabs audio for %s failed: %s", interviewer_voice or "default", type(exc).__name__)
            else:
                return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
    try:
        audio = await run_in_threadpool(DeterministicTextToSpeechProvider().generate_speech, question)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server question audio failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not generate question audio.") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
