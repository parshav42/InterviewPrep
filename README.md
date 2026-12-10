# InterviewAI

InterviewAI helps you prepare for job interviews with practice sessions tailored to your resume and target role.

<table>
  <tr>
    <td align="center">
      <strong>Try InterviewAI</strong><br />
      Practice an interview, get feedback, and build confidence.<br /><br />
      <a href="https://interviewai-backend-0hni.onrender.com/" target="_blank" rel="noopener noreferrer"><strong>https://interviewai-backend-0hni.onrender.com/</strong></a>
    </td>
  </tr>
</table>

## What you can do

- Try a free interview as a guest, then create an account to keep your history.
- Upload a resume and get role-specific interview questions.
- Practice by speaking or typing your answers.
- Receive feedback on your answers and interview performance.
- Use the app in your browser without installing anything.

## How to use the website

1. Open [InterviewAI](https://interviewai-backend-0hni.onrender.com/).
2. Choose **Continue as guest** or sign in.
3. Add your resume and the role you want to practice for.
4. Start an interview and answer each question by voice or text.
5. Review your feedback and use it to prepare for your next interview.

## Project structure

| Path | Purpose |
| --- | --- |
| `index.html`, `css/`, `js/` | Browser-based InterviewAI website |
| `backend/` | FastAPI API, database models, and interview services |
| `backend/migrations/` | Database schema migrations |
| `backend/tests/`, `e2e/` | Backend and browser tests |
| `docs/` | Development and manual testing guides |
| `DEPLOYMENT.md` | Deployment instructions |

## Run locally

You need Python 3 and the packages listed in `backend/requirements.txt`.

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

2. In a second terminal, serve the website:

   ```bash
   python3 -m http.server 5500
   ```

3. Open <http://127.0.0.1:5500/index.html>.

The local website connects to the API at `http://127.0.0.1:8002`. Alternatively, run the API from the `backend/` directory and open <http://127.0.0.1:8002/> to serve the website and API from one address.

## Run with Docker

From the repository root:

```bash
docker compose -f backend/docker-compose.yml up --build
```

The website and API are available at <http://127.0.0.1:8002/>. The default setup uses local development storage; see [backend/README.md](backend/README.md) to configure PostgreSQL or optional MinIO storage.

API health checks are available at <http://127.0.0.1:8002/health> and <http://127.0.0.1:8002/health/llm>.

## Voice interview

The website records your answer after the question plays. Pause when you finish or select **Submit answer**. The app sends the full recording to Whisper for final transcription. You can review the draft or retry if transcription is uncertain or unavailable. Satish builds follow-ups around your answers and can move to a prepared topic when needed. [Voice setup](DEPLOYMENT.md#voice-path)

## Run checks

```bash
cd backend && .venv/bin/pytest -q
cd ..
node --test js/useTabTitleAnimation.test.mjs
npm run e2e
docker compose -f backend/docker-compose.yml config -q
```

The browser tests use Node.js 20 or newer and start a local test backend with temporary data.

For a manual microphone and speech-recognition check, follow [docs/MANUAL_VOICE_TEST.md](docs/MANUAL_VOICE_TEST.md).

## Production and security

- Keep secrets in a local `.env` file or a deployment secret manager; never commit them.
- Set a strong `JWT_SECRET` and explicit `CORS_ORIGINS` for production.
- Use HTTPS, and configure shared rate limiting such as Redis when running multiple backend instances.
- Back up PostgreSQL before applying migrations.
- Configure and verify private file storage before accepting real resumes.
- Accounts use database-backed sessions and rate limits. The [authentication rollout](DEPLOYMENT.md#authentication-rollout) covers signing in after migration, staging email checks, and administrator MFA enrollment.
- Signup uses a six-digit email code sent through Brevo. **Resend verification** requests a new code. **Forgot password** sends a recovery link to the verified email address. See the [Brevo and verification setup](DEPLOYMENT.md#authentication-rollout).

See [backend/README.md](backend/README.md) for backend configuration and [DEPLOYMENT.md](DEPLOYMENT.md) for deployment guidance.
