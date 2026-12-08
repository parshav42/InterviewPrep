# InterviewAI Deployment

## Vercel frontend and Railway backend

Vercel serves the static workspace and admin pages. The browser sends requests and resume uploads directly to the Railway API. Railway runs FastAPI, PostgreSQL, and a private Ollama service in the same environment. Separate Railway volumes keep uploaded resumes and downloaded models across redeployments.

1. Choose the production Vercel hostname for this repository. Use that exact HTTPS origin in Railway's `CORS_ORIGINS`, with no trailing slash. Configure separate origins and services if you deploy a preview environment.
2. In Railway, link a new project and its production environment to the repository. Set `JWT_SECRET` and `CORS_ORIGINS` as **shared Railway variables**. Generate the JWT secret with `openssl rand -hex 32` in a private terminal and enter it on Railway. Set the CORS value as a JSON array such as `["https://your-app.vercel.app"]`.
3. Run `railway config plan` from the repository root. The [Railway configuration](.railway/railway.ts) defines the API, PostgreSQL, private Ollama, and their persistent volumes. Review the plan and apply it with `railway config apply`. The API runs migrations during startup and listens on Railway's `PORT`. The Ollama image downloads `qwen3:1.7b` and `nomic-embed-text` into its model volume on the first start.
4. Generate a public Railway domain for the `api` service. Keep the `ollama` and PostgreSQL services on the private network. Check `https://your-api.up.railway.app/health` and `https://your-api.up.railway.app/health/llm`. The second response should show `"reachable":true` after the models finish downloading.
5. In Vercel, import the same repository with the root directory set to the repository root. Set `INTERVIEW_API_BASE` to `https://your-api.up.railway.app/api` in the production environment and deploy. [Vercel configuration](vercel.json) builds the public assets into `dist/` and serves the admin page at `/admin`. The API URL is public configuration. Keep database, JWT, and provider credentials on Railway.

The Railway configuration keeps one API replica because it uses a mounted upload volume and processes interview jobs in the API process. Setup starts with an empty PostgreSQL database. Keep a backup before migrating data from a local database or upload directory.

For the admin console, open a shell on the deployed Railway `api` service and run `python scripts/seed.py` with `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` set for that shell. The normal startup command runs migrations and starts the API.

The Railway API also reads optional Razorpay credentials and the optional Brave Search key. If using Razorpay, set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` on Railway and set the webhook URL to the Railway API's `/api/payments/webhook` endpoint.

Use Vercel Pro or Enterprise for a commercial deployment. Railway charges for resource use, and Ollama's compute is a separate workload from the API. Check the applicable plans before provisioning services. [Vercel fair use](https://vercel.com/docs/limits/fair-use-guidelines) · [Railway pricing](https://docs.railway.com/pricing)

## Docker Compose prerequisites

- Docker Engine and Compose v2
- A reachable PostgreSQL instance or the included Compose database
- HTTPS termination for production
- A reachable LLM endpoint and any credentials required by the selected provider
- Credentials for S3-compatible storage

## Environment

Copy `backend/.env.example` to an ignored `backend/.env` and set placeholders before deployment:

- `APP_ENV=production`
- `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DB`
- `JWT_SECRET=<long-random-secret>`
- `CORS_ORIGINS=["https://app.example.com"]`
- `LLM_PROVIDER=ollama|huggingface|qwen_remote|mock`
- `OLLAMA_BASE_URL` and `OLLAMA_MODEL` for Ollama. The configured model must be installed on the Ollama server the backend can reach.
- `HF_TOKEN` for Hugging Face, or `LLM_BASE_URL` and `LLM_API_KEY` as applicable for a remote Qwen gateway
- `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, and `STORAGE_BUCKET`

Never commit real values.

### Voice path

The production interview flow prefers browser-native `speechSynthesis` and `SpeechRecognition`/`webkitSpeechRecognition`, so no speech-provider key is required for the main voice experience. Backend `/api/voice/transcribe` and `/api/voice/synthesize` use deterministic local adapters as fallbacks. Wire an external provider only when server-side audio processing is required.

## Commands

```bash
docker compose -f backend/docker-compose.yml config -q
docker compose -f backend/docker-compose.yml up --build -d
docker compose -f backend/docker-compose.yml ps
```

Migrations run before Uvicorn in the backend image. To inspect the migration head:

```bash
docker compose -f backend/docker-compose.yml exec backend alembic current
```

## Health checks

- `GET http://127.0.0.1:8002/` returns the InterviewAI frontend.
- `GET http://127.0.0.1:8002/health` returns `{"status":"ok","database":"ok"}`.
- `GET http://127.0.0.1:8002/health/llm` reports provider reachability.

Production must reject the development JWT secret and wildcard CORS. HSTS is emitted when `APP_ENV=production`; terminate TLS before the application.

## Manual voice check

Use Chrome on a laptop with a camera and microphone. Open the root URL, register, verify the email token, upload a valid PDF, create an interview, and enter the live view. Allow both permissions. Confirm the camera preview has a live image, the question is spoken, recognition begins after speech ends, the transcript appears, and three seconds of silence submits the answer and advances the question. End the interview and confirm final feedback renders. Repeat once with camera denied and once with microphone denied to check the corresponding fallback.

## Rollback

```bash
docker compose -f backend/docker-compose.yml down
git checkout <known-good-release>
docker compose -f backend/docker-compose.yml up --build -d
```

Restore the database from the latest verified backup if a migration rollback is required. Do not downgrade production schemas by deleting migration rows.
