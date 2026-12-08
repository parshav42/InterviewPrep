import logging
import subprocess
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.dependencies import current_user
from app.db.models.user import User
from app.services.voice_service import (
    AUDIO_FORMATS,
    MAX_AUDIO_BYTES,
    DeterministicTextToSpeechProvider,
    InvalidVoiceAudio,
    VoskSpeechProvider,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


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
    request: SynthesisRequest | None = None,
    text: Annotated[str | None, Query(min_length=1, max_length=5000)] = None,
) -> Response:
    question = request.text if request else text
    if not question or not question.strip():
        raise HTTPException(status_code=422, detail="Question text is required.")
    try:
        audio = await run_in_threadpool(DeterministicTextToSpeechProvider().generate_speech, question)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.warning("Server question audio failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Could not generate question audio.") from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
