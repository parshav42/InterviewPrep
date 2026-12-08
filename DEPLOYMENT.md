# InterviewAI Deployment

## Vercel frontend and Railway backend

Vercel serves the static workspace and admin pages. The browser sends requests and resume uploads directly to the Railway API. Railway runs FastAPI, PostgreSQL, and a private Ollama service for playbook embeddings. FastAPI calls Verda for chat completions. Separate Railway volumes keep uploaded resumes and downloaded embeddings models across redeployments.

1. Commit and push the deployment files to `main` on GitHub. Use Node.js 22 or newer and run `npm ci` from the repository root to install the Railway SDK. The Vercel build uses a separate static build command.
2. Create an empty Railway project. From the repository root, run `npx @railway/cli login` and `npx @railway/cli link`, then select that project and its production environment. In **Project Settings → Shared Variables**, set `JWT_SECRET`, `CORS_ORIGINS`, and `VERDA_INFERENCE_API_KEY`. Generate the JWT secret with `openssl rand -hex 32` and enter it on Railway. For the initial backend deploy, use `[]` as the value of `CORS_ORIGINS`.
3. Run `npx @railway/cli config plan` from the repository root. The [Railway configuration](.railway/railway.ts) defines the API, PostgreSQL, private Ollama, and their persistent volumes. Review the plan and apply it with `npx @railway/cli config apply`. The API runs migrations during startup and listens on Railway's `PORT`. The Ollama image downloads `nomic-embed-text` into its model volume on the first start.
4. In the `api` service's **Settings → Networking → Public Networking**, generate a public Railway domain. Keep `ollama` and PostgreSQL on the private network. Check `https://your-api.up.railway.app/health` and `https://your-api.up.railway.app/health/llm`. The second response should show `"provider":"verda"`, `"model":"deepseek-4-1-flash-1017"` and `"reachable":true`.
5. In Vercel, import the GitHub repository with **Other** as the framework preset and the repository root as the root directory. Set `INTERVIEW_API_BASE` to `https://your-api.up.railway.app/api` in the production environment and deploy. [Vercel configuration](vercel.json) builds the public assets into `dist/` and serves the admin page at `/admin`. The API URL is public configuration. Keep database, JWT, and provider credentials on Railway.
6. Replace `[]` in Railway's shared `CORS_ORIGINS` with the exact production Vercel origin, for example `["https://your-app.vercel.app"]`. Apply the staged changes to Railway. Open the Vercel site and test sign-in, resume upload, and a short interview. Use exact origins for any separate preview deployments.

The Railway configuration keeps one API replica because it uses a mounted upload volume and processes interview jobs in the API process. Setup starts with an empty PostgreSQL database. Keep a backup before migrating data from a local database or upload directory.

For the admin console, open a shell on the deployed Railway `api` service and run `python scripts/seed.py` with `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` set for that shell. The normal startup command runs migrations and starts the API.

The Railway API also reads optional Razorpay credentials and the optional Brave Search key. If using Razorpay, set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` on Railway and set the webhook URL to the Railway API's `/api/payments/webhook` endpoint.

Use Vercel Pro or Enterprise for a commercial deployment. Railway charges for resource use, and Ollama's compute is a separate workload from the API. Check the applicable plans before provisioning services. [Vercel fair use](https://vercel.com/docs/limits/fair-use-guidelines) · [Railway pricing](https://docs.railway.com/pricing)

## Switch an existing Render backend to Verda

1. Enable DeepSeek V4.1 Flash 1017 in your Verda project and create an inference key. [Verda quickstart](https://docs.verda.com/inference/quickstart/)
2. In **Render → Backend service → Environment**, set `VERDA_INFERENCE_API_KEY` and update `LLM_PROVIDER` to `verda`. Deploy the updated backend build with those settings. The model ID and 2,048 output-token limit are set by default. [Render environment variables](https://render.com/docs/configure-environment-variables)
3. Open `/health/llm` on the deployed backend and confirm `"reachable":true` for `deepseek-4-1-flash-1017`. This checks that the key can access the model without generating a completion.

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
- `LLM_PROVIDER=verda` and `VERDA_INFERENCE_API_KEY` for the default DeepSeek model
- `LLM_PROVIDER=ollama|huggingface|qwen_remote|mock` to select an alternate provider
- `OLLAMA_BASE_URL` and `OLLAMA_MODEL` for Ollama. The configured model must be installed on the Ollama server the backend can reach.
- `HF_TOKEN` for Hugging Face, or `LLM_BASE_URL` and `LLM_API_KEY` as applicable for a remote Qwen gateway
- `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, and `STORAGE_BUCKET`

Never commit real values.

### Voice path

By default the interview prefers browser speech services. The backend Docker image includes eSpeak NG for question playback and FFmpeg plus an English Vosk model for recorded answers. The model is downloaded and checksum-verified during the build.

To use ElevenLabs for the interviewer, add `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` to the Render or Railway backend service environment and redeploy. For local development, put them in `backend/.env`. Keep the key on the backend. The default model is `eleven_flash_v2_5` and `ELEVENLABS_MODEL_ID` can override it. Choose a voice your ElevenLabs account can use and copy its ID. The backend sends the spoken question text to ElevenLabs and uses eSpeak NG if the request fails. Candidate microphone audio follows the existing transcription path. [ElevenLabs voices](https://elevenlabs.io/app/voice-library) · [ElevenLabs text-to-speech API](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

If Vercel hosts the frontend separately, deploy the updated frontend as well.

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

Start an interview in Chrome and then in Brave. Allow the microphone and verify the welcome and question play. If the browser asks for a playback gesture, select **Repeat question**. Speak an answer and pause for about three seconds. Confirm the answer submits automatically, the next question plays, and final feedback renders. Repeat with microphone permission denied and confirm you can type an answer. [Voice verification checklist](docs/MANUAL_VOICE_TEST.md)

## Rollback

```bash
docker compose -f backend/docker-compose.yml down
git checkout <known-good-release>
docker compose -f backend/docker-compose.yml up --build -d
```

Restore the database from the latest verified backup if a migration rollback is required. Do not downgrade production schemas by deleting migration rows.
