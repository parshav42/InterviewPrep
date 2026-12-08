# InterviewAI

This project is a vanilla HTML/CSS/JS frontend with a FastAPI backend and PostgreSQL/SQLite-backed interview workflow. The browser flow is a voice interview: the AI asks a question, the browser speaks it with TTS, the microphone captures the answer, silence triggers auto-submit, and the backend evaluates the response.

## Local development

1. Start the API:
   ```bash
   cd backend
   cp .env.example .env
   python3 -m venv .venv
   . .venv/bin/activate
   pip install -r requirements.txt
   .venv/bin/alembic upgrade head
   .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
   ```
2. Serve the frontend:
   ```bash
   cd ..
   python3 -m http.server 5500
   ```
3. Open http://127.0.0.1:5500/index.html

## Docker

```bash
cd backend
docker compose -f docker-compose.yml up --build
```

The API listens on http://127.0.0.1:8002 and the frontend is served by the API itself at the same host root. The Postgres container is exposed on 5432. The default stack uses local/private storage unless MinIO is explicitly enabled with the storage profile.

## Health checks

- http://127.0.0.1:8002/health
- http://127.0.0.1:8002/health/llm
- http://127.0.0.1:8002/

## Browser media flow

- Camera requests use a separate `getUserMedia({ video: true, audio: false })` stream.
- Microphone requests enable echo cancellation and noise suppression.
- The microphone starts listening after the question audio ends.
- STT uses `SpeechRecognition`/`webkitSpeechRecognition` with `continuous` and `interimResults` enabled.
- A time-of-day welcome explains the hands-free flow. A pause of about three seconds after speech automatically submits the answer and starts the next question.
- Candidates can type their answer if microphone permission is denied or recording is unavailable.

The live interview prefers browser speech. If question playback fails, the server generates WAV audio with eSpeak NG. If browser recognition fails with the microphone still available, the browser detects when the candidate finishes speaking and sends the recording for English transcription with Vosk. Silence before an answer leaves the current question open. The Docker image includes both fallbacks.

## Verification commands

```bash
cd backend && .venv/bin/pytest -q
cd ..
node --test js/useTabTitleAnimation.test.mjs
npm run e2e
docker compose -f backend/docker-compose.yml config -q
```

The browser suite uses Node.js 20 or newer and a separate local backend with temporary test data.

## Manual hardware test

See [docs/MANUAL_VOICE_TEST.md](docs/MANUAL_VOICE_TEST.md) for full Chrome-on-device verification instructions.

## Production notes

- Store credentials in the deployment secret settings or an ignored local `.env`.
- Accounts use database-backed sessions and rate limits. The [authentication rollout](DEPLOYMENT.md#authentication-rollout) covers the one-time sign-in after migration, staging email checks, and administrator MFA enrollment.
- Sign in to **Settings → Account security** to resend verification or set up an authenticator when enabled. **Forgot password** on the sign-in page sends a recovery link to the verified address.

