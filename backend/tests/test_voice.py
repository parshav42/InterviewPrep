from app.services.voice_service import DeterministicTextToSpeechProvider


def test_server_text_to_speech_returns_wav():
    audio = DeterministicTextToSpeechProvider().generate_speech("Hello from InterviewAI.")

    assert audio.startswith(b"RIFF")
    assert b"WAVEfmt " in audio[:64]
    assert len(audio) > 44
