# InterviewAI backend

FastAPI backend for the existing vanilla frontend. PostgreSQL and S3-compatible storage are the production targets. Development defaults to SQLite and a private local object-storage adapter so the API can be tested without infrastructure.

## Local API

```bash
cd backend
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8002
```

OpenAPI is available at `http://127.0.0.1:8002/docs`. Run tests with `.venv/bin/pytest -q`.

For scanned resumes, install the English Tesseract data (`tesseract-ocr-eng` on Debian/Ubuntu). Set `TESSDATA_PREFIX` in `backend/.env` to the folder containing `eng.traineddata` if the backend cannot find it. The backend also checks `~/.local/share/InterviewPrep/tessdata` or the equivalent under `XDG_DATA_HOME`. The Docker image includes English OCR data.

For server voice fallback outside Docker, install `ffmpeg` and `espeak-ng`. From the repository root, run `python backend/scripts/install_voice_model.py` for English and `python backend/scripts/install_voice_model.py --language hi` for Hindi using the backend virtual environment. The installer caches the models in the user data directory. For custom locations, set `VOSK_MODEL_DIR` and `VOSK_HINDI_MODEL_DIR` to the respective model directories. The Docker build installs both models automatically.

Serve the frontend locally from the repository root with `python3 -m http.server 5500`; it uses `http://127.0.0.1:8002/api` by default.

## AI provider

Groq's GPT-OSS 120B is the default for resume and job analysis, personalized interview questions, answer scoring, and final feedback. Set `GROQ_API_KEY` in `backend/.env` or the backend service environment. `GROQ_MODEL` and `GROQ_MAX_TOKENS` override the defaults `openai/gpt-oss-120b` and `4096`. `/health/llm` checks that the configured model appears in the model list for your key. [Groq model documentation](https://console.groq.com/docs/model/openai/gpt-oss-120b)

Resume review shows basic suggestions from the extracted text while the AI review runs. If the AI service is unavailable, the candidate can keep the basic suggestions and retry the AI review using the saved resume.

Set `LLM_PROVIDER=verda` and `VERDA_INFERENCE_API_KEY` to use Verda. Set `LLM_PROVIDER=ollama` to use local chat with `qwen3:1.7b`, or set `LLM_PROVIDER=huggingface` and `HF_TOKEN` to use Hugging Face. `LLM_PROVIDER=mock` is available for tests and demos.

## Interview playbook retrieval

The interview service searches the PDFs in `native_info/` for guidance on openings, question formats, follow-ups, scoring, and final feedback. The search tool runs on the backend and passes up to two page-labeled excerpts to the interviewer. It indexes the playbook PDFs and preset search queries. Candidate resumes and answers stay outside the index.

With Ollama running, install the embedding model and use the CLI from `backend/` in your activated Python environment.

```bash
ollama pull nomic-embed-text
python -m app.services.interview_playbook index
python -m app.services.interview_playbook search scoring
python -m app.services.interview_playbook search "How should I probe a vague answer?" --limit 2
```

`native_info/playbook_index.json` stores passages, page numbers, embeddings, and the PDF fingerprints. The app reuses it across restarts and rebuilds it when the PDFs, configured embedding model, or indexing rules change. Built-in interview searches use cached vectors. Free-text CLI searches embed the query with Ollama. Set `PLAYBOOK_DIR` to use a different folder or `PLAYBOOK_RAG_ENABLED=false` to disable retrieval. The interviewer can continue with its standard prompts when the playbook is unavailable.

### Public web search

When the interviewer needs more information about a public technology or role-specific concept, it can request one web lookup. The backend sends a short topic to Wikipedia and Stack Overflow, brings a few excerpts back to the model, and asks it to form an interview question at the selected difficulty. Resume contents and candidate answers stay in the interview prompt. If the lookup or question revision fails, the interviewer uses its original question.

Public search is enabled by default. Set `INTERVIEW_WEB_SEARCH_ENABLED=false` to use local context only, or set `BRAVE_SEARCH_API_KEY` to add Brave's broader web results. The search endpoints are read-only and the application reuses recent results to keep follow-ups responsive.

Two opening questions are ready when the interview starts. They cover the candidate’s introduction and relevant experience. The configured chat model prepares the personalized round in the background and grades each answer after it is saved. With Groq, starting at question three, the interviewer tries one short follow-up based on the resume and recent answers. `INTERVIEW_FOLLOWUP_TIMEOUT_SECONDS` defaults to 1.7 seconds. If the request times out or the response is unusable, the app asks the prepared question or uses its built-in question bank. The results page waits for grading and the final review.

## Docker

From the repository root, run `docker compose -f backend/docker-compose.yml up --build`. The API and frontend are available at `http://127.0.0.1:8002` and Postgres is exposed on `5432`. Alembic runs before Uvicorn starts. The default stack keeps uploads in a Docker volume. To use the optional MinIO service, run Compose with `--profile storage`, create the private bucket, and set `STORAGE_ENDPOINT=http://storage:9000` and the matching storage credentials in `backend/.env`.

Compose reads `LLM_PROVIDER` and the provider settings from `backend/.env`. For Ollama, set `OLLAMA_BASE_URL` to an address the backend container can reach.

## Verification

```bash
cd backend && .venv/bin/pytest -q
cd ..
npm install
npx playwright install chromium --only-shell
npm run e2e
```

Playwright uses Node.js 20 or newer and starts a mock backend with its own temporary database and uploads on port 8010. The suite exercises registration, cookie sign-in, account recovery forms, admin access, resume review, simulated checkout, and interviews with fake camera and microphone input. Use the [manual device checklist](../docs/MANUAL_VOICE_TEST.md) to check real microphone permissions and speech recognition.

## Production checklist

- Keep `DATABASE_URL`, `JWT_SECRET`, provider keys, and storage credentials in a secret manager or the ignored `.env`.
- Use `APP_ENV=production`, HTTPS, a strong random `JWT_SECRET`, and explicit `CORS_ORIGINS`. Session CSRF values and rate-limit keys are derived from `JWT_SECRET`, so all API replicas must share it.
- Back up PostgreSQL before applying migrations and run `alembic upgrade head` during deployment.
- Configure S3/MinIO credentials and verify private object access, retention, and deletion.
- Follow the [authentication rollout](../DEPLOYMENT.md#authentication-rollout) for the session cutover, Resend setup, and optional administrator MFA.

For PostgreSQL, set `DATABASE_URL` in an ignored `.env` and run `docker compose up --build`. The default Compose stack uses private local storage because the public MinIO image is unavailable in the current registry environment. To enable MinIO in an environment where the image is reachable, run `docker compose --profile storage up --build` and configure the storage credentials. Never put real JWT, database, LLM, or storage secrets in source control.

## Frontend connection

The frontend uses the same origin as the API when served by FastAPI. Local static frontend servers on ports 4173 and 5500 use the same hostname on port 8002. You can set `window.INTERVIEW_API_BASE` before the module loads to override the API base. After registration, sign in through `POST /api/auth/login`. The browser stores the session cookie and the frontend keeps the CSRF value in memory. `GET /api/auth/session` restores the signed-in user and supplies the CSRF value on refresh. Include `X-CSRF-Token` on authenticated state-changing requests.

## Security boundaries

- Passwords use Argon2. PostgreSQL stores digests of opaque session and email-action tokens. The session cookie expires after 60 minutes by default and logout revokes it in the database.
- Login, registration, verification, reset, and MFA throttles use shared database counters. A blocked request returns HTTP 429 with `Retry-After`.
- Brevo sends single-use, six-digit email codes. The database stores keyed HMAC-SHA256 digests. Codes expire after five minutes, allow five attempts, and are replaced when resending after the 60-second cooldown. Production blocks unverified registered accounts from authenticated resources. Successful verification creates a cookie session for accounts that can sign in without an authenticator. Password reset links expire after 30 minutes and preserve enrolled MFA.
- User-facing queries always scope by the authenticated user ID.
- Admin routes require the `ADMIN` role, can also require a session authenticated with TOTP, and record protected user-detail views in `admin_audit_logs`.
- Resume files use generated private keys and are never served as public URLs.
- Analytics metadata drops known credential and private-content keys.
- Audio providers are interfaces and raw audio is not persisted by default.

Configure the LLM and S3-compatible storage before production deployment. When `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, and `STORAGE_SECRET_KEY` are set, private resume objects use S3/MinIO; otherwise development falls back to `STORAGE_LOCAL_ROOT`.
