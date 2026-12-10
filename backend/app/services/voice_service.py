import asyncio
from array import array
from dataclasses import dataclass
import json
import logging
from io import BytesIO
from functools import lru_cache
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Lock
from time import perf_counter
from urllib.parse import quote
import wave

import httpx

from app.core.config import InterviewerVoice, InterviewLanguage, Settings, get_settings

MAX_AUDIO_BYTES = 16 * 1024 * 1024
MAX_AUDIO_SECONDS = 300
SAMPLE_RATE = 16000
logger = logging.getLogger(__name__)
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


def decode_recording(audio: bytes, audio_format: str) -> bytes:
    result = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-nostdin", "-threads", "1",
            "-protocol_whitelist", "pipe", "-f", audio_format, "-i", "pipe:0",
            # Decode one extra second so overlong audio is rejected instead of submitted in part.
            "-map", "0:a:0", "-vn", "-t", str(MAX_AUDIO_SECONDS + 1),
            "-ar", str(SAMPLE_RATE), "-ac", "1", "-f", "s16le", "pipe:1",
        ],
        input=audio, capture_output=True, timeout=6, check=False,
    )
    if result.returncode or not result.stdout:
        raise InvalidVoiceAudio("This recording could not be read. Try again or type your answer.")
    return result.stdout


def encode_flac(pcm: bytes) -> bytes:
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1",
         "-i", "pipe:0", "-c:a", "flac", "-compression_level", "1", "-f", "flac", "pipe:1"],
        input=pcm, capture_output=True, timeout=4, check=True,
    )
    return result.stdout


TECHNICAL_TERMS = (
    "Python", "Java", "JavaScript", "TypeScript", "SQL", "SQLite", "PostgreSQL", "MySQL", "MongoDB",
    "Redis", "Kafka", "RabbitMQ", "REST API", "GraphQL", "gRPC", "Django", "Flask", "FastAPI",
    "LangChain", "LangGraph", "RAG", "LLM", "OpenAI", "PyTorch", "TensorFlow", "Docker", "Kubernetes",
    "Terraform", "Ollama", "Groq", "NumPy", "Pandas", "scikit-learn", "Machine Learning", "Neural Networks",
    "Vector Databases", "Embeddings", "Transformers", "FAISS", "ChromaDB", "React", "Node.js",
    "AWS", "Azure", "C++", "C#", "Go", "Rust", "Git", "CI/CD", "Jenkins",
)
TERM_PATTERNS = {
    term: re.compile(rf"(?<![\w+#]){re.escape(term)}(?![\w+#])", re.IGNORECASE) for term in TECHNICAL_TERMS
}


def transcription_prompt(language: InterviewLanguage, context: tuple[str, ...] = ()) -> str:
    terms = {}
    for item in context:
        for term, pattern in TERM_PATTERNS.items():
            if pattern.search(item):
                terms.setdefault(term, None)
    prompt = "Verbatim English interview speech." if language == "en" else "हिंदी इंटरव्यू की बातचीत, अंग्रेज़ी के तकनीकी शब्दों के साथ।"
    if terms:
        prompt += " Technical spellings when spoken: " + ", ".join(list(terms)[:14]) + "."
    return prompt


@dataclass(frozen=True)
class WhisperTranscript:
    text: str
    needs_review: bool = False


class NoSpeechDetected(InvalidVoiceAudio):
    pass


class WhisperUnavailable(RuntimeError):
    def __init__(self, category: str, status: int | None = None, retry_after: str | None = None):
        super().__init__(category)
        self.category = category
        self.status = status
        self.retry_after = retry_after


def validate_whisper_result(payload: object) -> WhisperTranscript:
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str):
        raise WhisperUnavailable("invalid_response")
    if not any(char.isalnum() for char in text):
        raise NoSpeechDetected("Whisper did not recognize any speech. Retry the recording or type your answer.")
    segments = payload.get("segments", [])
    segments = [item for item in segments if isinstance(item, dict)] if isinstance(segments, list) else []

    def uncertain(segment: dict, key: str, threshold: float, *, below: bool = False) -> bool:
        value = segment.get(key)
        return isinstance(value, (int, float)) and (value < threshold if below else value >= threshold)

    if segments and all(uncertain(segment, "no_speech_prob", 0.6) for segment in segments):
        raise NoSpeechDetected("Whisper did not recognize any speech. Retry the recording or type your answer.")
    needs_review = any(
        uncertain(segment, "no_speech_prob", 0.6) or uncertain(segment, "avg_logprob", -1.0, below=True)
        or uncertain(segment, "compression_ratio", 2.4)
        for segment in segments
    )
    return WhisperTranscript(text.strip(), needs_review)


class GroqTranscriptionProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.api_key = (
            settings.groq_api_key.get_secret_value().strip()
            if settings.groq_transcription_enabled and settings.groq_api_key else ""
        )
        self.available = bool(self.api_key)
        self.model = settings.groq_transcription_model
        self.timeout = settings.groq_transcription_timeout_seconds
        self.client = client
        self.request_attempts: list[dict] = []

    def health(self) -> dict:
        return {
            "recorded_transcription": "groq" if self.available else "unavailable",
            "model": self.model,
        }

    async def transcribe_pcm(
        self, pcm: bytes, language: InterviewLanguage = "en", *, prompt: str | None = None,
    ) -> WhisperTranscript:
        if not self.available:
            raise WhisperUnavailable("not_configured")
        duration = len(pcm) / (SAMPLE_RATE * 2)
        if duration > MAX_AUDIO_SECONDS:
            raise InvalidVoiceAudio(f"Recordings can be up to {MAX_AUDIO_SECONDS // 60} minutes long. Submit a shorter answer.")
        samples = array("h", pcm)
        if not samples or (max(samples) < 32 and min(samples) > -32):
            raise NoSpeechDetected("No speech was recorded. Check your microphone and try again.")
        timeout = self.timeout
        if duration >= 30:
            # Keep long uploads lossless while moving fewer bytes over the network.
            compressed = await asyncio.to_thread(encode_flac, pcm)
            audio_file = ("answer.flac", compressed, "audio/flac")
            timeout += min(14, duration / 8)
        else:
            audio = BytesIO()
            with wave.open(audio, "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(SAMPLE_RATE)
                wav_file.writeframes(pcm)
            audio_file = ("answer.wav", audio.getvalue(), "audio/wav")
        options = {
            "model": self.model, "response_format": "verbose_json", "language": language,
            "temperature": "0", "prompt": prompt or transcription_prompt(language),
        }
        if self.client is not None:
            return await self._transcribe(self.client, audio_file, options, timeout)
        async with httpx.AsyncClient() as client:
            return await self._transcribe(client, audio_file, options, timeout)

    async def _transcribe(
        self, client: httpx.AsyncClient, audio_file: tuple[str, bytes, str], options: dict, timeout: float,
    ) -> WhisperTranscript:
        for attempt in range(2):
            started = perf_counter()
            status = None
            error = None
            delay = 0.25
            retryable = False
            try:
                async with asyncio.timeout(timeout):
                    response = await client.post(
                        "https://api.groq.com/openai/v1/audio/transcriptions",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        files={"file": audio_file},
                        data=options, timeout=timeout,
                    )
                status = response.status_code
                response.raise_for_status()
                return validate_whisper_result(response.json())
            except httpx.HTTPStatusError as exc:
                retry_after = exc.response.headers.get("Retry-After")
                category = "rate_limited" if status == 429 else "upstream_http_error"
                error = WhisperUnavailable(category, status, retry_after)
                try:
                    delay = max(0.25, float(retry_after)) if retry_after is not None else delay
                except ValueError:
                    delay = float("inf")
                retryable = (status in {408, 429} or status >= 500) and delay <= 1
            except (TimeoutError, httpx.TimeoutException):
                error = WhisperUnavailable("timeout")
                retryable = True
            except httpx.RequestError:
                error = WhisperUnavailable("network")
                retryable = True
            except asyncio.CancelledError:
                error = WhisperUnavailable("cancelled")
                raise
            except NoSpeechDetected:
                error = WhisperUnavailable("no_speech")
                raise
            except WhisperUnavailable as exc:
                error = exc
                raise
            except ValueError:
                error = WhisperUnavailable("invalid_response")
            finally:
                diagnostics = {
                    "provider": "groq", "model": self.model, "language": options["language"],
                    "upload_format": audio_file[2], "upload_bytes": len(audio_file[1]),
                    "status": status, "retry_count": attempt, "latency_ms": round((perf_counter() - started) * 1000),
                    "error_category": error.category if error else None,
                }
                self.request_attempts.append(diagnostics)
                logger.info("whisper_request %s", json.dumps(diagnostics))
            if not retryable or attempt:
                raise error
            await asyncio.sleep(delay)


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
