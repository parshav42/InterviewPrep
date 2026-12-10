import asyncio
import json
from io import BytesIO
from functools import lru_cache
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import BoundedSemaphore, Lock
from urllib.parse import quote
import wave

import httpx

from app.core.config import InterviewerVoice, InterviewLanguage, Settings, get_settings

MAX_AUDIO_BYTES = 6 * 1024 * 1024
MAX_AUDIO_SECONDS = 120
SAMPLE_RATE = 16000
GROQ_TRANSCRIPTION_TIMEOUT_SECONDS = 7
INTERVIEW_VOICES = {
    "technical": InterviewerVoice.SUDHIR,
    "hr": InterviewerVoice.OMKAR,
    "behavioral": InterviewerVoice.SAMMRUDHI,
    "mixed": InterviewerVoice.PURVA,
}
AUDIO_FORMATS = {
    "audio/webm": "matroska",
    "video/webm": "matroska",
    "audio/ogg": "ogg",
    "audio/mp4": "mov",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}
_transcription_slot = BoundedSemaphore(1)
_model_lock = Lock()


class InvalidVoiceAudio(ValueError):
    pass


@lru_cache(maxsize=1)
def load_speech_model(model_dir: Path):
    from vosk import Model, SetLogLevel

    if not model_dir.is_dir():
        raise RuntimeError("The voice model has not been installed")
    SetLogLevel(-1)
    return Model(str(model_dir))


def get_speech_model(model_dir: Path):
    with _model_lock:
        return load_speech_model(model_dir)


def speech_model_dir(settings: Settings, language: InterviewLanguage) -> Path:
    return settings.vosk_hindi_model_dir if language == "hi" else settings.vosk_model_dir


class VoskTranscription:
    def __init__(self, language: InterviewLanguage = "en") -> None:
        from vosk import KaldiRecognizer

        model = get_speech_model(speech_model_dir(get_settings(), language))
        self.recognizer = KaldiRecognizer(model, SAMPLE_RATE)
        self.recognizer.SetWords(True)
        self.segments: list[str] = []
        self.word_confidences: list[float] = []

    def add_segment(self, payload: str) -> None:
        result = json.loads(payload)
        self.segments.append(result["text"])
        self.word_confidences.extend(word["conf"] for word in result.get("result", []))

    @property
    def confidence(self) -> float | None:
        return sum(self.word_confidences) / len(self.word_confidences) if self.word_confidences else None

    def accept(self, pcm: bytes, *, preview: bool = False) -> str | None:
        if self.recognizer.AcceptWaveform(pcm):
            self.add_segment(self.recognizer.Result())
        if preview:
            partial = json.loads(self.recognizer.PartialResult())["partial"]
            return " ".join(segment for segment in [*self.segments, partial] if segment)
        return None

    def finish(self) -> str:
        self.add_segment(self.recognizer.FinalResult())
        return " ".join(segment for segment in self.segments if segment)


class VoskSpeechProvider:
    def transcribe_audio(self, audio: bytes, content_type: str, speech_start_ms: int = 0, language: InterviewLanguage = "en") -> str:
        if not _transcription_slot.acquire(blocking=False):
            raise RuntimeError("Server transcription is busy")
        try:
            pcm = self.decode_audio(audio, AUDIO_FORMATS[content_type], speech_start_ms)
            transcription = VoskTranscription(language)
            for offset in range(0, len(pcm), 8000):
                transcription.accept(pcm[offset:offset + 8000])
            return transcription.finish()
        finally:
            _transcription_slot.release()

    @staticmethod
    def decode_audio(audio: bytes, audio_format: str, speech_start_ms: int = 0) -> bytes:
        result = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-nostdin", "-threads", "1",
                "-protocol_whitelist", "pipe", "-f", audio_format, "-i", "pipe:0",
                "-map", "0:a:0", "-vn", "-t", str(MAX_AUDIO_SECONDS),
                "-ar", str(SAMPLE_RATE), "-ac", "1", "-f", "s16le", "pipe:1",
            ],
            input=audio,
            capture_output=True,
            timeout=20,
            check=False,
        )
        if result.returncode or not result.stdout:
            raise InvalidVoiceAudio("This recording could not be read. Record your answer again.")
        pcm = result.stdout
        offset = speech_start_ms * SAMPLE_RATE // 1000 * 2
        return pcm[offset:] if 0 < offset <= len(pcm) - SAMPLE_RATE // 5 * 2 else pcm


class GroqTranscriptionProvider:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = (
            settings.groq_api_key.get_secret_value().strip()
            if settings.groq_transcription_enabled and settings.groq_api_key else ""
        )
        self.available = bool(self.api_key)
        self.transport = transport

    async def transcribe_pcm(self, pcm: bytes, language: InterviewLanguage = "en") -> str:
        if not self.available:
            raise RuntimeError("Groq transcription is disabled")
        audio = BytesIO()
        with wave.open(audio, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(SAMPLE_RATE)
            wav_file.writeframes(pcm)
        timeout = GROQ_TRANSCRIPTION_TIMEOUT_SECONDS
        options = {"model": "whisper-large-v3-turbo", "response_format": "json", "language": language, "temperature": "0"}
        if language == "hi":
            options["model"] = "whisper-large-v3"
            options["prompt"] = "हिंदी में इंटरव्यू की बातचीत जिसमें अंग्रेज़ी के तकनीकी शब्द भी बोले गए हैं। English terms keep their original spelling."
        async with asyncio.timeout(timeout), httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                files={"file": ("answer.wav", audio.getvalue(), "audio/wav")},
                data=options,
            )
            response.raise_for_status()
        payload = response.json()
        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str):
            raise ValueError("Groq returned an invalid transcription")
        return text.strip()


class DeterministicTextToSpeechProvider:
    def generate_speech(self, text: str, language: InterviewLanguage = "en") -> bytes:
        payload = " ".join(text.split())
        executable = shutil.which("espeak-ng") or shutil.which("espeak")
        if not executable:
            raise RuntimeError("Server text-to-speech is not installed")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "voice.wav"
            subprocess.run(
                [executable, "-v", "hi" if language == "hi" else "en-us", "-s", "155", "-w", str(output), "--stdin"],
                input=payload.encode(),
                check=True,
                capture_output=True,
                timeout=15,
            )
            return output.read_bytes()


class ElevenLabsTextToSpeechProvider:
    def __init__(
        self, settings: Settings, interviewer_voice: InterviewerVoice | None = None, *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = settings.elevenlabs_api_key
        self.voice_id = settings.elevenlabs_voice_id_for(interviewer_voice)
        self.model_id = settings.elevenlabs_model_id
        self.timeout = settings.elevenlabs_timeout_seconds
        self.transport = transport

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.voice_id)

    async def generate_speech(self, text: str, language: InterviewLanguage = "en") -> bytes:
        if not self.api_key or not self.voice_id:
            raise RuntimeError("ElevenLabs voice is not configured")
        payload = {"text": text, "model_id": self.model_id}
        if language == "hi":
            payload["language_code"] = language
        async with asyncio.timeout(self.timeout), httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            response = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{quote(self.voice_id, safe='')}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": self.api_key.get_secret_value(), "Accept": "audio/mpeg"},
                json=payload,
            )
            response.raise_for_status()
        content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
        if content_type not in {"audio/mpeg", "audio/mp3"} or not response.content:
            raise RuntimeError("ElevenLabs returned no MP3 audio")
        return response.content
