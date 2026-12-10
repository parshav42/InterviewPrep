import asyncio
from email import policy
from email.parser import BytesParser
from io import BytesIO
import json
from uuid import UUID
import wave

import httpx
import pytest
from pydantic import SecretStr
from starlette.websockets import WebSocketDisconnect

from app.api import interviews, voice
from app.core.config import get_settings
from app.db.database import SessionLocal
from app.db.models.domain import Interview, InterviewQuestion, InterviewStatus
from app.services.interview_questions import INTERVIEW_CLOSING_TEXT
from tests.session_helpers import auth_headers, login_account, register_account, session_headers
from tests.test_resumes import pdf_bytes
from app.services.voice_service import DeterministicTextToSpeechProvider, ElevenLabsTextToSpeechProvider, GroqTranscriptionProvider


def test_server_text_to_speech_returns_wav():
    audio = DeterministicTextToSpeechProvider().generate_speech("Hello from InterviewAI.")

    assert audio.startswith(b"RIFF")
    assert b"WAVEfmt " in audio[:64]
    assert len(audio) > 44


def test_live_transcription_checks_session_and_origin_and_accepts_audio_as_it_arrives(client, monkeypatch):
    accepted = []
    languages = []

    class Transcription:
        confidence = 0.92

        def __init__(self, language):
            languages.append(language)

        def accept(self, pcm, *, preview=False):
            accepted.append(pcm)
            if preview:
                return "My spoken" if len(accepted) == 5 else "My spoken answer"

        def finish(self):
            return "My spoken answer."

    monkeypatch.setattr(voice, "VoskTranscription", Transcription)
    url = "/api/voice/transcribe/live"
    headers = auth_headers(client, "live-voice@example.com")
    for rejected in [
        {"Origin": "http://testserver"},
        {**headers, "Origin": "https://untrusted.example"},
    ]:
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect(url, headers=rejected):
                pass
        assert error.value.code == 1008

    chunks = [b"\x00\x00" * 1600] * 5
    with client.websocket_connect(url, headers={**headers, "Origin": "http://testserver"}) as socket:
        for batch, partial in enumerate(("My spoken", "My spoken answer"), 1):
            for chunk in chunks:
                socket.send_bytes(chunk)
            assert socket.receive_json() == {"processed_bytes": batch * sum(map(len, chunks)), "partial_text": partial}
        socket.send_text("finish")
        assert socket.receive_json() == {"text": "My spoken answer.", "confidence": 0.92}
    assert accepted == chunks * 2
    with client.websocket_connect(f"{url}?language=hi", headers={**headers, "Origin": "http://testserver"}) as socket:
        for chunk in chunks:
            socket.send_bytes(chunk)
        assert socket.receive_json()["partial_text"]
    assert languages == ["en", "hi"]


def test_optional_groq_transcription_sends_only_the_answer_and_falls_back(client, monkeypatch):
    settings = get_settings().model_copy(update={"groq_api_key": SecretStr("test-groq-key")})
    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    samples = b"\x01\x00" * 8000
    audio = BytesIO()
    with wave.open(audio, "wb") as wav_file:
        wav_file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav_file.writeframes(b"\x00\x00" * 16000 + samples)
    calls = []
    local = []
    upstream_status = 200

    def groq(request):
        calls.append(request)
        body = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode() + request.content,
        )
        parts = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) for part in body.iter_parts()}
        with wave.open(BytesIO(parts["file"]), "rb") as wav_file:
            assert wav_file.readframes(wav_file.getnframes()) == samples
        assert request.headers["Authorization"] == "Bearer test-groq-key"
        if parts["language"] == b"hi":
            assert parts["model"] == b"whisper-large-v3"
            assert b"English terms" in parts["prompt"]
        else:
            assert parts["model"] == b"whisper-large-v3-turbo"
        return httpx.Response(upstream_status, json={"text": "Cloud transcript"})

    def transcribe_locally(self, recording, content_type, speech_start_ms, language):
        assert language == "en"
        local.append(speech_start_ms)
        assert self.decode_audio(recording, voice.AUDIO_FORMATS[content_type], speech_start_ms) == samples
        return "Local transcript"

    monkeypatch.setattr(voice, "GroqTranscriptionProvider", lambda settings: GroqTranscriptionProvider(
        settings, transport=httpx.MockTransport(groq),
    ))
    monkeypatch.setattr(voice.VoskSpeechProvider, "transcribe_audio", transcribe_locally)
    headers = auth_headers(client, "optional-transcription@example.com")

    def transcribe(offset=1000, language="en", refine=False):
        return client.post("/api/voice/transcribe", headers=headers, data={
            "speech_start_ms": offset, "language": language, "refine": str(refine).lower(),
        }, files={
            "audio": ("answer.wav", audio.getvalue(), "audio/wav"),
        })

    assert client.get("/api/voice/settings", headers=headers).json()["use_live_transcription"] is True
    assert client.get("/api/voice/settings", headers=headers).json()["refine_recorded_transcription"] is False
    assert client.get("/health/voice").json() == {"recorded_transcription": "vosk"}
    assert transcribe().json() == {"text": "Local transcript"}
    assert local == [1000] and not calls

    settings.groq_transcription_enabled = True
    assert client.get("/api/voice/settings", headers=headers).json()["use_live_transcription"] is True
    assert client.get("/api/voice/settings", headers=headers).json()["refine_recorded_transcription"] is True
    assert client.get("/health/voice").json() == {"recorded_transcription": "groq"}
    assert transcribe().json() == {"text": "Cloud transcript"}
    assert local == [1000] and len(calls) == 1
    assert transcribe(language="hi", refine=True).json() == {"text": "Cloud transcript"}
    assert transcribe(-1).status_code == 422

    upstream_status = 429
    assert transcribe(language="hi", refine=True).status_code == 503
    assert local == [1000]
    assert transcribe().json() == {"text": "Local transcript"}
    assert local == [1000, 1000] and len(calls) == 4


def test_elevenlabs_voice_uses_owned_interview_text_and_falls_back(client, monkeypatch):
    settings = get_settings().model_copy(update={
        "elevenlabs_api_key": SecretStr("test-voice-key"),
        "elevenlabs_voice_id": "voice-test-id",
        "elevenlabs_timeout_seconds": 0.1,
    })
    requests = []
    upstream_status = 200
    slow = False

    async def elevenlabs(request):
        requests.append(request)
        if slow:
            await asyncio.sleep(2)
        return httpx.Response(upstream_status, headers={"content-type": "audio/mpeg"}, content=b"mock MP3")

    def register(email):
        assert register_account(client, email).status_code == 201
        response = login_account(client, email)
        headers = session_headers(response)
        client.cookies.clear()
        return UUID(response.json()["user"]["id"]), headers

    _, other = register("other-voice@example.com")
    user_id, owner = register("owner-voice@example.com")
    settings_response = client.get("/api/voice/settings", headers=owner).json()
    assert settings_response["use_server_synthesis"] is False
    assert settings_response["use_live_transcription"] is True
    assert all(not option["available"] for option in settings_response["interviewer_voices"])
    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    monkeypatch.setattr(voice, "ElevenLabsTextToSpeechProvider", lambda settings, interviewer_voice=None:
        ElevenLabsTextToSpeechProvider(settings, interviewer_voice, transport=httpx.MockTransport(elevenlabs)))
    settings_response = client.get("/api/voice/settings", headers=owner).json()
    assert settings_response["use_server_synthesis"] is True
    assert settings_response["use_live_transcription"] is True
    for period in ("morning", "afternoon", "evening"):
        settings_response = client.get("/api/voice/settings", headers=owner, params={"period": period})
        assert settings_response.json()["welcome_text"].startswith(f"Good {period}!")
        assert "Satish Khoche from InterviewAI" in settings_response.json()["welcome_text"]
    assert client.get("/api/voice/settings").status_code == 401

    text = "Describe a project you led."
    with SessionLocal() as db:
        interview = Interview(
            user_id=user_id, interview_type="Behavioral", difficulty="Beginner",
            duration_target_minutes=15, status=InterviewStatus.IN_PROGRESS,
        )
        db.add(interview)
        db.flush()
        question = InterviewQuestion(
            interview_id=interview.id, question_number=1, question_text=f"Hi Voice, welcome. {text}",
            category="Behavioral", difficulty="Beginner",
        )
        db.add(question)
        db.commit()
        question_id = str(question.id)
        interview_id = interview.id

    payload = {"text": text, "question_id": question_id}
    response = client.post("/api/voice/synthesize", headers=owner, json=payload)
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == b"mock MP3"
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.elevenlabs.io/v1/text-to-speech/voice-test-id?output_format=mp3_44100_128"
    assert request.headers["xi-api-key"] == "test-voice-key"
    assert json.loads(request.content) == {"text": text, "model_id": "eleven_flash_v2_5"}

    for headers, body in [(other, payload), (owner, {**payload, "text": "Unrelated text"}), (owner, {"text": text})]:
        assert client.post("/api/voice/synthesize", headers=headers, json=body).content.startswith(b"RIFF")
    assert len(requests) == 1

    upstream_status = 429
    fallback = client.post("/api/voice/synthesize", headers=owner, json=payload)
    assert fallback.status_code == 200
    assert fallback.headers["content-type"] == "audio/wav"
    assert fallback.content.startswith(b"RIFF")
    assert len(requests) == 2

    upstream_status = 200
    slow = True
    timed_out = client.post("/api/voice/synthesize", headers=owner, json=payload)
    assert timed_out.status_code == 200 and timed_out.headers["content-type"] == "audio/wav"
    assert len(requests) == 3
    slow = False
    welcome = client.get("/api/voice/settings?period=afternoon", headers=owner).json()["welcome_text"]
    introduction = client.post("/api/voice/synthesize", headers=owner, json={**payload, "text": f"{welcome} {text}"})
    assert introduction.headers["content-type"] == "audio/mpeg"
    assert json.loads(requests[-1].content)["text"] == f"{welcome} {text}"

    acknowledgment = {"text": "Mm-hmm.", "interview_id": str(interview_id)}
    request_count = len(requests)
    assert client.post("/api/voice/synthesize", headers=other, json=acknowledgment).content.startswith(b"RIFF")
    assert len(requests) == request_count
    cue = client.post("/api/voice/synthesize", headers=owner, json=acknowledgment)
    assert cue.headers["content-type"] == "audio/mpeg"
    assert json.loads(requests[-1].content)["text"] == "Mm-hmm."

    with SessionLocal() as db:
        db.get(Interview, interview_id).status = InterviewStatus.COMPLETED
        db.commit()
    assert client.post("/api/voice/synthesize", headers=owner, json=acknowledgment).content.startswith(b"RIFF")
    assert len(requests) == request_count + 1
    closing = client.post("/api/voice/synthesize", headers=owner, json={
        "text": INTERVIEW_CLOSING_TEXT, "interview_id": str(interview_id),
    })
    assert closing.headers["content-type"] == "audio/mpeg"
    assert json.loads(requests[-1].content)["text"] == INTERVIEW_CLOSING_TEXT


def test_interview_type_selects_the_voice_for_greeting_and_closing(client, monkeypatch):
    settings = get_settings().model_copy(update={
        "elevenlabs_api_key": SecretStr("test-voice-key"),
        "elevenlabs_voice_id": "default-voice",
        "elevenlabs_voice_id_sudhir": "sudhir-voice",
        "elevenlabs_voice_id_omkar": " omkar-voice ",
        "elevenlabs_voice_id_sammrudhi": "sammrudhi-voice",
        "elevenlabs_voice_id_purva": "purva-voice",
    })
    requests = []

    async def elevenlabs(request):
        requests.append(request)
        return httpx.Response(200, headers={"content-type": "audio/mpeg"}, content=b"mock MP3")

    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    monkeypatch.setattr(interviews, "get_settings", lambda: settings)
    monkeypatch.setattr(voice, "ElevenLabsTextToSpeechProvider", lambda settings, interviewer_voice=None:
        ElevenLabsTextToSpeechProvider(settings, interviewer_voice, transport=httpx.MockTransport(elevenlabs)))
    headers = auth_headers(client, "named-voice@example.com")
    voices = [
        ("Technical Interview", "technical", "Sudhir"),
        ("HR", "hr", "Omkar"),
        ("Behavioral Interview", "behavioral", "Sammrudhi"),
        ("Mixed", "mixed", "Purva"),
    ]
    options = client.get("/api/voice/settings", headers=headers).json()["interviewer_voices"]
    assert options == [
        {"interview_type": key, "key": name.lower(), "name": name, "available": True}
        for _, key, name in voices
    ]

    resume = client.post("/api/resumes/upload", headers=headers, files={
        "file": ("resume.pdf", pdf_bytes(), "application/pdf"),
    }).json()
    payload = {"resume_id": resume["id"], "difficulty": "Beginner", "duration_target_minutes": 15}
    for interview_type, _, name in voices:
        voice_key = name.lower()
        created = client.post("/api/interviews", headers=headers, json={**payload, "interview_type": interview_type})
        assert created.status_code == 201
        interview_id = created.json()["id"]
        started = client.post(f"/api/interviews/{interview_id}/start", headers=headers)
        assert started.status_code == 200
        resumed = client.get(f"/api/interviews/{interview_id}", headers=headers).json()
        assert resumed["interviewer_voice"] == voice_key
        assert resumed["interviewer_name"] == name

        welcome = client.get("/api/voice/settings", headers=headers, params={
            "period": "afternoon", "interviewer_voice": voice_key,
        }).json()
        assert welcome["use_server_synthesis"] is True
        assert f"I'm {name} from InterviewAI." in welcome["welcome_text"]
        question = client.get(f"/api/interviews/{interview_id}/questions/current", headers=headers).json()
        greeting = client.post("/api/voice/synthesize", headers=headers, json={
            "text": f"{welcome['welcome_text']} {question['question_text']}", "question_id": question["id"],
        })
        assert greeting.headers["content-type"] == "audio/mpeg"
        acknowledgment = client.post("/api/voice/synthesize", headers=headers, json={
            "text": "Okay.", "interview_id": interview_id,
        })
        assert acknowledgment.headers["content-type"] == "audio/mpeg"
        assert client.post(f"/api/interviews/{interview_id}/end", headers=headers).status_code == 200
        closing = client.post("/api/voice/synthesize", headers=headers, json={
            "text": INTERVIEW_CLOSING_TEXT, "interview_id": interview_id,
        })
        assert closing.headers["content-type"] == "audio/mpeg"

    assert [request.url.path for request in requests] == [
        f"/v1/text-to-speech/{name.lower()}-voice" for _, _, name in voices for _ in range(3)
    ]
    settings.elevenlabs_voice_id_sudhir = ""
    fallback = client.post("/api/interviews", headers=headers, json={**payload, "interview_type": "Technical"})
    assert fallback.status_code == 201
    assert fallback.json()["interviewer_voice"] is None
