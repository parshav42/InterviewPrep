import logging
import subprocess
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.core.config import get_settings
from app.db.database import get_db
from app.db.models.domain import Interview, InterviewQuestion, InterviewStatus
from app.db.models.user import User
from app.services.interview_questions import INTERVIEW_CLOSING_TEXT
from app.services.voice_service import (
    AUDIO_FORMATS,
    MAX_AUDIO_BYTES,
    DeterministicTextToSpeechProvider,
    ElevenLabsTextToSpeechProvider,
    InvalidVoiceAudio,
    VoskSpeechProvider,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    question_id: UUID | None = None
    interview_id: UUID | None = None


@router.get("/settings")
def voice_settings(user: Annotated[User, Depends(current_user)]) -> dict[str, bool]:
    return {"use_server_synthesis": ElevenLabsTextToSpeechProvider(get_settings()).available}


def cloud_speech_text(request: SynthesisRequest, user_id: UUID, db: Session) -> str | None:
    if request.question_id:
        question = db.scalar(
            select(InterviewQuestion.question_text)
            .join(Interview, InterviewQuestion.interview_id == Interview.id)
            .where(
                InterviewQuestion.id == request.question_id,
                Interview.user_id == user_id,
                Interview.status == InterviewStatus.IN_PROGRESS,
            )
        )
        return question if question == request.text else None
    if request.interview_id and request.text == INTERVIEW_CLOSING_TEXT:
        completed = db.scalar(
            select(Interview.id).where(
                Interview.id == request.interview_id,
                Interview.user_id == user_id,
                Interview.status == InterviewStatus.COMPLETED,
            )
        )
        return INTERVIEW_CLOSING_TEXT if completed else None
    return None


@router.post("/transcribe")
async def transcribe(
    user: Annotated[User, Depends(current_user)],
    audio: Annotated[UploadFile, File()],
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
        text = await run_in_threadpool(VoskSpeechProvider().transcribe_audio, recording, content_type)
    except InvalidVoiceAudio as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server transcription failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not transcribe your recording. Please retry.") from exc
    return {"text": text}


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
    provider = ElevenLabsTextToSpeechProvider(get_settings())
    cloud_text = cloud_speech_text(request, user.id, db) if provider.available and request else None
    if cloud_text:
        try:
            audio = await provider.generate_speech(cloud_text)
        except httpx.HTTPStatusError as exc:
            logger.warning("ElevenLabs question audio failed with status %s", exc.response.status_code)
        except (TimeoutError, httpx.HTTPError, RuntimeError) as exc:
            logger.warning("ElevenLabs question audio failed: %s", type(exc).__name__)
        else:
            return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
    try:
        audio = await run_in_threadpool(DeterministicTextToSpeechProvider().generate_speech, question)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server question audio failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not generate question audio.") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
