from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Protocol


class SpeechToTextProvider(Protocol):
    def transcribe_audio(self, audio: bytes, content_type: str) -> str: ...


class TextToSpeechProvider(Protocol):
    def generate_speech(self, text: str) -> bytes: ...


class UnconfiguredSpeechProvider:
    def transcribe_audio(self, audio: bytes, content_type: str) -> str:
        _ = (audio, content_type)
        raise RuntimeError("Speech-to-text provider is not configured")


class UnconfiguredTextToSpeechProvider:
    def generate_speech(self, text: str) -> bytes:
        _ = text
        raise RuntimeError("Text-to-speech provider is not configured")


class DeterministicSpeechProvider:
    def transcribe_audio(self, audio: bytes, content_type: str) -> str:
        _ = content_type
        return "Audio response received." if audio else ""


class DeterministicTextToSpeechProvider:
    def generate_speech(self, text: str) -> bytes:
        payload = " ".join((text or "").split()).strip()[:5000]
        if not payload:
            raise RuntimeError("Text-to-speech text is required")
        executable = shutil.which("espeak-ng") or shutil.which("espeak")
        if not executable:
            raise RuntimeError("Server text-to-speech is not installed")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "voice.wav"
            subprocess.run(
                [executable, "-v", "en-us", "-s", "155", "-w", str(output), payload],
                check=True,
                capture_output=True,
                timeout=30,
            )
            if not output.is_file():
                raise RuntimeError("Server text-to-speech returned no audio")
            return output.read_bytes()
