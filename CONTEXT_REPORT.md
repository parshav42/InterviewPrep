# CONTEXT_REPORT

This document is a pre-change implementation audit for the InterviewAI repository at `/home/parshav/interview_prep`.

## 1. Repo map

### 1.1 Directory tree (3 levels)

```text
/home/parshav/interview_prep/
├── .git/
├── .private_uploads/
├── backend/
│   ├── .env
│   ├── .env.example
│   ├── .pytest_cache/
│   ├── .venv/
│   ├── Dockerfile
│   ├── README.md
│   ├── REMOTE_LLM.md
│   ├── SECURITY_ROTATION_CHECKLIST.md
│   ├── alembic.ini
│   ├── app/
│   │   ├── agents/
│   │   ├── api/
│   │   ├── core/
│   │   ├── db/
│   │   ├── main.py
│   │   ├── middleware/
│   │   ├── ml/
│   │   ├── schemas/
│   │   └── services/
│   ├── docker-compose.yml
│   ├── interviewai.db
│   ├── migrations/
│   │   ├── versions/
│   │   ├── env.py
│   │   ├── __init__.py
│   │   └── script.py.mako
│   ├── qa-admin.db
│   ├── qa-duration.db
│   ├── qa-matrix.db
│   ├── requirements.txt
│   ├── scripts/
│   │   └── seed.py
│   ├── start.sh
│   ├── test_interviewai.db
│   └── tests/
├── css/
│   └── styles.css
├── docs/
│   └── MANUAL_VOICE_TEST.md
├── e2e/
│   └── interview.spec.js
├── js/
│   ├── api.js
│   ├── app.js
│   ├── useTabTitleAnimation.mjs
│   ├── useTabTitleAnimation.test.mjs
│   └── voice.js
├── .gitignore
├── DEPLOYMENT.md
├── README.md
├── admin.html
├── admin.js
├── browser-qa.db
├── favicon.svg
├── index.html
├── interviewai.db
├── node_modules/
├── package-lock.json
├── package.json
├── playwright.config.js
├── render.yaml
├── test-results/
└── .private_uploads/
```

### 1.2 Main entrypoints

- Frontend root entry: `/home/parshav/interview_prep/index.html` loads `/js/app.js` via `<script type="module" src="js/app.js?v=integration5"></script>`.
- Admin UI entry: `/home/parshav/interview_prep/admin.html` loads `/admin.js`.
- Backend API entry: `/home/parshav/interview_prep/backend/app/main.py` boots the FastAPI app and mounts static frontend assets.
- Backend process entry: `/home/parshav/interview_prep/backend/start.sh` runs Alembic + seed + uvicorn.

### 1.3 Package manager, scripts, dependencies, dev commands

Frontend package manager:

- `/home/parshav/interview_prep/package.json`
- Package manager: npm
- Scripts:
  - `npm run e2e` -> `playwright test`
- Dependencies:
  - `@playwright/test` ^1.55.0
  - `playwright` ^1.63.0

Backend package manager:

- `/home/parshav/interview_prep/backend/requirements.txt`
- No poetry/pipenv; standard pip/venv.
- Typical dev commands (from `/home/parshav/interview_prep/backend/README.md`):

```bash
cd backend
cp .env.example .env
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8002
```

Frontend local serving:

```bash
cd ..
python3 -m http.server 5500
```

### 1.4 How frontend is served in dev and production

- Dev: root frontend is served directly from the repo root by Python `http.server 5500`; the app calls local API base `http://127.0.0.1:8002/api` in `/home/parshav/interview_prep/js/api.js`.
- Production/combined deployment: FastAPI serves `/`, `/index.html`, `/admin.html`, `/css`, and `/js` directly from `/home/parshav/interview_prep/backend/app/main.py` using `FastAPI StaticFiles` and `FileResponse`.
- Docker stack: `backend/docker-compose.yml` exposes backend on `8002`, Postgres on `5432`, MinIO on `9000`/`9001`.
- Render deployment config: `/home/parshav/interview_prep/render.yaml` points to the Docker image and `healthCheckPath: /health`.

---

## 2. Backend architecture

### 2.1 FastAPI app structure

Core app files:

- `/home/parshav/interview_prep/backend/app/main.py` — app creation, CORS, security headers, static mounts, startup DB bootstrapping, routes `/health`, `/`, `/admin`, `/favicon.ico`.
- `/home/parshav/interview_prep/backend/app/core/config.py` — environment settings and production validation.
- `/home/parshav/interview_prep/backend/app/core/security.py` — JWT creation/validation and password hashing helpers.
- `/home/parshav/interview_prep/backend/app/db/database.py` — SQLAlchemy engine/session factory.
- `/home/parshav/interview_prep/backend/app/api/dependencies.py` — `current_user` and `admin_user` dependency guards.
- `/home/parshav/interview_prep/backend/app/db/models/` — SQLAlchemy models.
- `/home/parshav/interview_prep/backend/app/services/` — resume, storage, LLM, credit, voice, usage services.
- `/home/parshav/interview_prep/backend/app/schemas/` — request/response models.
- `/home/parshav/interview_prep/backend/app/middleware/llm_rate_limit.py` — per-user minutely AI request limiter.

### 2.2 Every API route summary

| Method | Path | Auth required? | Request shape | Response shape | Source file |
|---|---|---:|---|---|---|
| POST | `/api/auth/register` | No | `RegisterRequest` (`email`, `password`, `full_name`) | `AuthResponse` with access token and user | `/home/parshav/interview_prep/backend/app/api/auth.py` |
| POST | `/api/auth/login` | No | `LoginRequest` | `AuthResponse` | `/home/parshav/interview_prep/backend/app/api/auth.py` |
| POST | `/api/auth/logout` | Yes (Bearer optional) | Authorization header | 204 No Content | `/home/parshav/interview_prep/backend/app/api/auth.py` |
| POST | `/api/auth/verify-email` | No | `?token=` query param | `{"status":"verified"}` | `/home/parshav/interview_prep/backend/app/api/auth.py` |
| GET | `/api/user/profile` | Yes | None | `UserResponse` | `/home/parshav/interview_prep/backend/app/api/users.py` |
| GET | `/api/user/credits` | Yes | None | `{"balance_minutes": int, "balance_interviews": int}` | `/home/parshav/interview_prep/backend/app/api/users.py` |
| PATCH | `/api/user/profile` | Yes | `full_name` query param | `UserResponse` | `/home/parshav/interview_prep/backend/app/api/users.py` |
| DELETE | `/api/user/account` | Yes | None | 204 | `/home/parshav/interview_prep/backend/app/api/users.py` |
| DELETE | `/api/user/data` | Yes | None | counts of removed records | `/home/parshav/interview_prep/backend/app/api/users.py` |
| GET | `/api/user/export` | Yes | None | JSON account/export dump | `/home/parshav/interview_prep/backend/app/api/users.py` |
| POST | `/api/resumes/upload` | Yes | multipart `UploadFile` PDF/DOCX | `ResumeResponse` | `/home/parshav/interview_prep/backend/app/api/resumes.py` |
| GET | `/api/resumes` | Yes | None | list of `ResumeResponse` | `/home/parshav/interview_prep/backend/app/api/resumes.py` |
| GET | `/api/resumes/{resume_id}` | Yes | None | `ResumeResponse` | `/home/parshav/interview_prep/backend/app/api/resumes.py` |
| DELETE | `/api/resumes/{resume_id}` | Yes | None | 204 | `/home/parshav/interview_prep/backend/app/api/resumes.py` |
| POST | `/api/jobs` | Yes | `JobCreate` (`title`, `job_description`) | `JobResponse` | `/home/parshav/interview_prep/backend/app/api/jobs.py` |
| GET | `/api/jobs` | Yes | None | list of `JobResponse` | `/home/parshav/interview_prep/backend/app/api/jobs.py` |
| GET | `/api/jobs/{job_id}` | Yes | None | `JobResponse` | `/home/parshav/interview_prep/backend/app/api/jobs.py` |
| DELETE | `/api/jobs/{job_id}` | Yes | None | 204 | `/home/parshav/interview_prep/backend/app/api/jobs.py` |
| POST | `/api/interviews` | Yes | `InterviewCreate` (`resume_id`, `job_id`, `interview_type`, `difficulty`, `duration_target_minutes`) | `InterviewResponse` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| GET | `/api/interviews` | Yes | None | list of interview summaries | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| GET | `/api/interviews/{interview_id}` | Yes | None | `InterviewResponse` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| POST | `/api/interviews/{interview_id}/start` | Yes | None | `InterviewResponse` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| POST | `/api/interviews/{interview_id}/answer` | Yes | `AnswerCreate` (`question_id`, `answer_text`, `response_duration_seconds`, optional `skipped`) | `AnswerResponse` with `next_question`, `feedback_url`, `closing_text` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| GET | `/api/interviews/{interview_id}/questions/current` | Yes | None | question object or 204 if complete | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| POST | `/api/interviews/{interview_id}/end` | Yes | `?abandon` optional | `InterviewResponse` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| GET | `/api/interviews/{interview_id}/feedback` | Yes | None | list of `FeedbackResponse` | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| DELETE | `/api/interviews/{interview_id}` | Yes | None | 204 | `/home/parshav/interview_prep/backend/app/api/interviews.py` |
| POST | `/api/analytics/events` | Yes | `AnalyticsEventCreate` (`event_name`, `metadata`) | `{"status":"accepted"}` | `/home/parshav/interview_prep/backend/app/api/analytics.py` |
| POST | `/api/payments/create-order` | Yes | `{"plan":"starter" | "pro"}` | `{order_id, amount_paise, key_id, credits, interviews}` | `/home/parshav/interview_prep/backend/app/api/payments.py` |
| POST | `/api/payments/verify` | Yes | Razorpay verify payload | `{"status":"paid", "balance_minutes":..., "balance_interviews":...}` | `/home/parshav/interview_prep/backend/app/api/payments.py` |
| POST | `/api/payments/webhook` | No (signature header) | raw Razorpay webhook body | `{"status":"processed"}` or ignored | `/home/parshav/interview_prep/backend/app/api/payments.py` |
| POST | `/api/voice/transcribe` | Yes | multipart audio upload | `{"text":"..."}` | `/home/parshav/interview_prep/backend/app/api/voice.py` |
| POST | `/api/voice/synthesize` | Yes | `text` parameter | WAV audio bytes | `/home/parshav/interview_prep/backend/app/api/voice.py` |
| GET | `/api/admin/dashboard` | Yes (ADMIN) | None | metrics summary | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/users` | Yes (ADMIN) | `page`, `page_size`, `search` | paginated users | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/users/{user_id}/resume` | Yes (ADMIN) | None | binary resume file | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/users/{user_id}/media/{media_id}` | Yes (ADMIN) | None | binary media file | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/users/{user_id}/download-all` | Yes (ADMIN) | None | ZIP bundle | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/users/{user_id}` | Yes (ADMIN) | None | user profile + resume + interviews + media | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/interviews` | Yes (ADMIN) | None | interview list | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/resumes` | Yes (ADMIN) | None | resume list | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/analytics` | Yes (ADMIN) | None | analytics summary | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/ai-usage` | Yes (ADMIN) | None | LLM usage metrics | `/home/parshav/interview_prep/backend/app/api/admin.py` |
| GET | `/api/admin/audit-logs` | Yes (ADMIN) | None | audit log list | `/home/parshav/interview_prep/backend/app/api/admin.py` |

Notes:

- Some routes are mounted at `/api/...` through `app.include_router` in `/home/parshav/interview_prep/backend/app/main.py`.
- `get_llm_service().health()` is exposed at `/health/llm` in the root app.
- OpenAPI docs are served by FastAPI at `/docs` by default.

### 2.3 Auth flow

Implementation details from `/home/parshav/interview_prep/backend/app/api/auth.py` and `/home/parshav/interview_prep/backend/app/core/security.py`:

- Registration:
  - `register()` lowercases the email, rejects duplicates, hashes password via `hash_password` from `pwdlib.PasswordHash`.
  - Creates `User` and `ensure_credit_account(...)` call so every user starts with one credit.
  - Creates `UserSession`, commits, then returns an `AuthResponse` with `access_token` and `token_type="bearer"`.
  - Adds a 24h email verification token to the response in `response.verification_token`.
- Login:
  - Checks the password with `verify_password(...)` and rejects inactive accounts.
- Token creation/validation:
  - `create_access_token(subject, session_id)` creates JWT with claims `sub`, `sid`, `exp`.
  - `decode_access_token()` verifies with `jwt.decode(..., settings.jwt_secret, algorithms=[...])`.
  - `current_user()` in `/home/parshav/interview_prep/backend/app/api/dependencies.py` validates both user UUID and active, non-ended session.
- Roles:
  - `UserRole` enum in `/home/parshav/interview_prep/backend/app/db/models/user.py` has `USER` and `ADMIN`.
  - `admin_user` dependency enforces `UserRole.ADMIN`.
- Credits:
  - `Credit` model has `balance_minutes` and `CreditTransaction` records.
  - `ensure_credit_account` starts new users with 1 credit in `/home/parshav/interview_prep/backend/app/services/credit_service.py`.
- Refresh tokens:
  - No refresh-token implementation was found in the repo. `UNKNOWN`: whether the frontend or backend is intended to support refresh tokens. Verify with `grep -R "refresh_token\|/refresh" /home/parshav/interview_prep/backend`.

### 2.4 Interview flow

Interview lifecycle is implemented in `/home/parshav/interview_prep/backend/app/api/interviews.py`.

- `create_interview()` validates `resume_id` and optional `job_id`, then creates an `Interview` record. It also marks the user as using one credit at `start_interview()` via `debit_interviews()`.
- `start_interview()` sets status to `IN_PROGRESS`, calls `debit_interviews`, then generates the first question using `get_structured_llm_service().generate_question(...)` and stores it in `InterviewQuestion`.
- `submit_answer()`:
  - validates answer length, duration, question ownership, and duplicate feedback handling;
  - classifies answer as `skip`, `short`, `vague`, etc. with `classify_answer()` and `classify_answer_quality()`;
  - calls structured LLM evaluation via `evaluate_answer(...)`;
  - creates `Answer` + `Feedback` + next `InterviewQuestion` if the interview continues;
  - sets interview to `COMPLETED` and computes final feedback once max questions are reached or the interview is ended;
  - returns `AnswerResponse` with `next_question`, `is_complete`, and `feedback_url` when complete.
- `end_interview()` computes final feedback and marks `InterviewStatus.COMPLETED`.
- Fallback behavior:
  - `fallback_final_feedback()` is used when LLM generation fails.
  - `MockLLMProvider` in `/home/parshav/interview_prep/backend/app/services/llm/mock_provider.py` generates deterministic fake scores and questions when `LLM_PROVIDER=mock`.

### 2.5 Resume flow

Resume upload logic: `/home/parshav/interview_prep/backend/app/api/resumes.py`.

- Accepts only PDF or DOCX via `ALLOWED = {".pdf": ..., ".docx": ...}`.
- Validates size against `get_settings().max_resume_size_bytes` (default 10MB).
- Extracts text using `extract_resume_text(content, file.filename)`, which calls PyMuPDF/Python-docx under the hood.
- Calls `get_structured_llm_service().analyze_resume(text)`, then merges the result with a regex/heuristic fallback from `parse_profile(text)`.
- Stores bytes using `PrivateStorage` and saves metadata in `Resume`.
- Privacy/security: resume files are written to a private local path or S3-compatible bucket; keys are generated as `uploads/{user_id}/{uuid4()}{ext}`.
- `PrivateStorage` detects S3 when `STORAGE_ENDPOINT` + access key + secret key are present; otherwise it falls back to `STORAGE_LOCAL_ROOT` (default `.private_uploads`).

### 2.6 Voice/LLM flow

- LLM provider stack:
  - `/home/parshav/interview_prep/backend/app/services/llm/factory.py`
  - `/home/parshav/interview_prep/backend/app/services/llm/service.py`
  - `/home/parshav/interview_prep/backend/app/services/llm/huggingface_provider.py`
  - `/home/parshav/interview_prep/backend/app/services/llm/qwen_provider.py`
  - `/home/parshav/interview_prep/backend/app/services/llm/mock_provider.py`
- `LLM_PROVIDER` values supported by config: `mock`, `huggingface`, `qwen_remote`.
- Voice endpoints:
  - `/api/voice/transcribe` and `/api/voice/synthesize` in `/home/parshav/interview_prep/backend/app/api/voice.py` are deterministic local adapters, not real providers.
  - `DeterministicSpeechProvider` returns a constant text string for any uploaded audio; `DeterministicTextToSpeechProvider` emits a minimal WAV header and content.
- External providers and secrets:
  - `LLM_API_KEY`, `HF_TOKEN`, `SPEECH_API_KEY`, `TTS_API_KEY` are defined in `/home/parshav/interview_prep/backend/.env.example`.
  - The current code does not appear to implement a real server-side STT/TTS provider beyond the deterministic adapters.

### 2.7 Payment flow

Payment code lives in `/home/parshav/interview_prep/backend/app/api/payments.py`.

- Plan catalog:
  - `starter`: 1 interview, ₹49 (`4900` paise)
  - `pro`: 10 interviews, ₹499 (`49900` paise)
- Create order:
  - `create_order()` creates a Razorpay order with `razorpay.Client(auth=(key_id, key_secret))`.
  - Saves a `PaymentOrder` row with `razorpay_order_id`, `amount_paise`, `credits_minutes`, `status="CREATED"`.
- Verify payment:
  - `verify_payment()` hashes `order_id|payment_id` with `hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()` and compares with the supplied signature using `hmac.compare_digest(...)`.
  - If valid, calls `_fulfill_order()` which marks order as `PAID` and grants credits via `grant_minutes()`.
- Webhook:
  - `/api/payments/webhook` verifies `X-Razorpay-Signature` using `RAZORPAY_WEBHOOK_SECRET`.
  - Ignores non-`payment.captured` events.
  - Finds the matching `PaymentOrder` and credits the user.

### 2.8 Admin flow

Admin endpoints: `/home/parshav/interview_prep/backend/app/api/admin.py`.

- Role enforcement: `Depends(admin_user)` in the `admin_user` dependency. If user role != `ADMIN`, returns 403.
- Protected routes include dashboards, user lists, resume download, AI usage metrics, analytics, and audit logs.
- Audit logging: `audit(...)` creates `AdminAuditLog` records with `admin_user_id`, target info, and client IP.
- Data access pattern is explicit by user ID and admin-only endpoints are protected by auth and role checks.

### 2.9 Error handling, logging, CORS, middleware

- CORS is set in `/home/parshav/interview_prep/backend/app/main.py` with `CORSMiddleware` and `allow_origins=settings.cors_origins`.
- Security headers are set in the `security_headers` middleware:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: same-origin`
  - `Content-Security-Policy: default-src 'self'; ...`
  - `Strict-Transport-Security` only in production.
- Logging: several routes log errors via `logger.exception(...)` and a few exceptions are converted into 4xx/5xx HTTP errors.
- Rate limiting: only LLM rate limiting is implemented, and it is in-memory/process-local in `/home/parshav/interview_prep/backend/app/middleware/llm_rate_limit.py`.
- Missing: no global exception middleware, no API versioning, no structured request logging, no Redis-backed rate limiting shared across instances.

---

## 3. Database and migrations

### 3.1 Tables/models and relationships

Source: `/home/parshav/interview_prep/backend/app/db/models/user.py` and `/home/parshav/interview_prep/backend/app/db/models/domain.py`.

| Table | Purpose | Key columns/constraints | Relationships |
|---|---|---|---|
| `users` | Auth/account record | `id`, `email` unique+indexed, `password_hash`, `full_name`, `role`, `is_active`, `email_verified`, timestamps | One-to-many to `sessions`, `resumes`, `jobs`, `interviews`, `answers`, `ai_usage`, `credits`, `payment_orders` |
| `sessions` | User auth session tracking | `user_id` FK, `started_at`, `ended_at`, `last_activity_at`, device/browser metadata | Many-to-one `users` |
| `resumes` | Parsed resume documents | `user_id`, `storage_key` unique, `file_type`, `file_size`, `extracted_text`, `parsed_profile_json`, `deleted_at` | One-to-many `interviews` |
| `jobs` | Job descriptions and parsed analysis | `user_id`, `title`, `company_name`, `job_description`, `parsed_analysis_json` | One-to-many `interviews` |
| `interviews` | Interview instance | `resume_id`, `job_id`, `interview_type`, `difficulty`, `duration_target_minutes`, `started_at`, `ended_at`, `status`, `overall_score`, `final_feedback_json` | One-to-many `interview_questions`, `ai_usage`; many-to-one `users` |
| `interview_media` | Captured media metadata | `user_id`, `interview_id`, `media_type`, `storage_key`, `metadata_json`, `captured_at` | Many-to-one `users` and `interviews` |
| `interview_questions` | One Q per interview step | `interview_id`, `question_number`, `question_text`, `category`, `difficulty`, `probe_count` | Many-to-one `interviews`; one-to-many `answers` |
| `answers` | Candidate answer records | `question_id`, `user_id`, `answer_text`, `audio_storage_key`, `response_duration_seconds`, `quality_signal`, `skipped` | Many-to-one `interview_questions` and `users`; one-to-one `feedback` |
| `feedback` | AI grading of each answer | `answer_id` unique, numeric scores, `strengths`, `weaknesses`, `suggestions`, `ai_feedback` | One-to-one `answers` |
| `ai_usage` | LLM usage & cost accounting | `user_id`, `interview_id`, `provider`, `model`, `request_type`, `input_tokens`, `output_tokens`, `estimated_cost`, `latency_ms`, `status`, `error_type` | Many-to-one `users`, `interviews` |
| `credits` | User interview credits | `user_id` unique, `balance_minutes`, `updated_at` | One-to-one `users` |
| `credit_transactions` | Credit ledger | `user_id`, `amount_minutes`, `transaction_type`, `payment_reference` | Many-to-one `users` |
| `payment_orders` | Razorpay checkout state | `user_id`, `razorpay_order_id` unique, `razorpay_payment_id` unique, `amount_paise`, `credits_minutes`, `status` | Many-to-one `users` |
| `analytics_events` | Client event logging | `user_id`, `event_name`, `event_timestamp`, `session_id`, `interview_id`, `metadata_json` | Many-to-one `users`, `sessions`, `interviews` |
| `admin_audit_logs` | Admin actions | `admin_user_id`, `action`, `target_type`, `target_id`, `timestamp`, `ip_address`, `metadata_json` | Many-to-one `users` |

Notes:

- Tables mostly use UUID primary keys and timezone-aware datetimes.
- `storage_key` fields are unique in `resumes` and `interview_media`.
- `Job` and `Resume` JSON fields store parsed output as raw JSON.

### 3.2 Alembic migration structure and current head

Migration directory: `/home/parshav/interview_prep/backend/migrations/versions/`.

Current head (verified): `2c0d4b97c9a5`.

Migration chain observed:

- `0001_initial`
- `0002_ai_usage_and_job_analysis`
- `0003_interview_final_feedback`
- `0004_align_user_email_index`
- `f93e91889d04_add_payment_orders_table`
- `reset_credits_to_one`
- `ec74a53e234c_add_quality_signal_to_answers`
- `c9715e5f8701_add_probe_tracking_and_skip_flag`
- `2c0d4b97c9a5_add_interview_media_table` (head)

Exact command used to verify:

```bash
cd /home/parshav/interview_prep/backend && . .venv/bin/activate && alembic heads
```

### 3.3 Local SQLite vs production PostgreSQL differences

- `Settings.database_url` defaults to SQLite (`sqlite:///./interviewai.db`) in `/home/parshav/interview_prep/backend/app/core/config.py`.
- `database.py` sets `connect_args={"check_same_thread": False}` when SQLite is used.
- PostgreSQL is the production target; `/home/parshav/interview_prep/backend/.env.example` uses a PostgreSQL DSN and `.env.example` includes `DATABASE_URL=******HOST:5432/DATABASE`.
- Alembic migrations are written to handle both; the upgrade script uses `sa.Enum` types and certain `batch_alter_table`/`op.execute` branches for SQLite and Postgres.
- Potential mismatch: `Settings.normalize_database_url()` converts `postgresql://` or `postgres://` to `postgresql+psycopg://` for SQLAlchemy.

### 3.4 Raw SQL, transactions, risky queries

- `Base.metadata.create_all(bind=engine)` runs on startup when `APP_ENV=development` and DB is SQLite (`/home/parshav/interview_prep/backend/app/main.py`).
- `health()` endpoint executes `SELECT 1` directly via SQLAlchemy text.
- Payment verification uses inline string signature construction and DB row locking via `with_for_update()` in `/home/parshav/interview_prep/backend/app/api/payments.py`.
- Credit updates are optimistic+transaction-like via `UPDATE ... WHERE ...` in `/home/parshav/interview_prep/backend/app/services/credit_service.py`.
- Potential risk: `delete_user_data()` uses `db.query(...).filter(...).delete(synchronize_session=False)` without cascades or explicit transaction safety; it is a bulk-delete path but the repo is single-instance.
- Potential risk: SQLAlchemy JSON fields store unvalidated arbitrary content, and some admin endpoints expose file metadata and resume/media IDs directly.

---

## 4. Frontend architecture

### 4.1 Responsibilities of key files

- `/home/parshav/interview_prep/index.html` — hoists the app root and loads CSS + external Razorpay checkout script.
- `/home/parshav/interview_prep/js/api.js` — API base URL detection, auth token storage, fetch wrappers, domain-specific helpers for auth, resume, jobs, interviews, payments, and user endpoints.
- `/home/parshav/interview_prep/js/voice.js` — browser `speechSynthesis` and `SpeechRecognition` wrappers, media permission helpers.
- `/home/parshav/interview_prep/js/app.js` — the entire app logic: auth, dashboard, practice flow, resume upload, interview engine, TTS/STT orchestration, buy-flow, result screens.
- `/home/parshav/interview_prep/js/useTabTitleAnimation.mjs` — tab-title/favicon animation when the tab is hidden or blurred.
- `/home/parshav/interview_prep/css/styles.css` — most UI styling and the "InterviewAI" design system.

### 4.2 App state management and routing/screens

- `state` object in `/home/parshav/interview_prep/js/app.js` stores all runtime state: `view`, `authMode`, `user`, `creditBalance`, `resumes`, `jobs`, `interviews`, `resume`, `jobDescription`, `interviewId`, `currentQuestionId`, `transcript`, `interimTranscript`, `processingAnswer`, and voice-specific fields.
- UI render functions are embedded in the same file; there is no dedicated router framework or state library.
- Screen states are driven by `state.view` values such as `auth`, `dashboard`, `resume`, `setup`, `interview`, `history`, `results`, `profile`.
- Authentication persistence uses `localStorage` key `interviewai_access_token` in `/home/parshav/interview_prep/js/api.js`.

### 4.3 Interview UI flow

- `initializeRealtimeInterview()` in `/home/parshav/interview_prep/js/app.js` constructs `BrowserSpeechToTextProvider` and `BrowserTextToSpeechProvider`.
- Question display:
  - `state.remoteQuestion` is fetched from `/api/interviews/{id}/questions/current` and rendered in the interview panel.
- TTS:
  - `speakCurrentQuestion()` checks `state.speaker` and `state.textToSpeech.available`; if available, it speaks the current question and then calls `beginListening()` when finished.
- STT:
  - `beginListening()` sets `state.answerStartedAt` and starts continuous recognition.
  - `onInterim` updates transcript while speaking.
  - `onFinal` concatenates final transcript results and schedules auto-submit using `scheduleAnswerSubmission()`.
- Silence detection:
  - `VOICE_SILENCE_TIMEOUT_MS = 30000`
  - `MAX_SILENCE_TIMEOUT_MS = 60000`
  - After a quiet period, if the transcript is non-empty, `submitVoiceAnswer()` runs; if still empty after longer timeout, `handleSilenceSkip()` is used.
- Text fallback:
  - If STT is unavailable, `beginListening()` sets `sttFallback = true`, shows a manual text fallback, and instructs the user to type.
- Manual answer UI is shown in the interview panel when speech is unavailable or the user needs to type.

### 4.4 Resume upload and interview setup flow

- `handleFile(file)` in `/home/parshav/interview_prep/js/app.js` validates PDF/DOCX and 10MB limit, then calls `resumeApi.upload(file)`.
- Uploaded resume data is stored in `state.resume`, with parsed metadata and preview text.
- Setup flow: `prepare-interview` button posts to `/api/jobs` and then `/api/interviews` using the selected role, job description, resume, and interview settings.
- If credits are exhausted (`error?.status === 402 || error?.detail === 'no_credits'`), it opens the buy panel.

### 4.5 Payment UI flow

- `openBuyPanel()` in `/home/parshav/interview_prep/js/app.js` creates a modal with plan buttons and calls `paymentApi.createOrder(plan)`.
- It initializes Razorpay checkout via `new window.Razorpay({...})` and then calls `paymentApi.verify(...)` on handler success.
- On success, it refreshes credits via `refreshCredits()` and shows a toast.

### 4.6 Admin UI flow

- `/home/parshav/interview_prep/admin.html` hosts an admin sign-in form and a dashboard.
- `/home/parshav/interview_prep/admin.js` authenticates against `/api/auth/login`, ensures `user.role === 'ADMIN'`, then loads `/api/admin/dashboard` and `/api/admin/users`.
- It renders usage metrics and a user table, and supports download links for resume/media bundles.

### 4.7 Browser compatibility assumptions and fallbacks

- Requires browser support for `speechSynthesis`, `SpeechRecognition`/`webkitSpeechRecognition`, `getUserMedia`, and `fetch`.
- The app explicitly checks `if (!navigator.mediaDevices?.getUserMedia) throw ...` in `/home/parshav/interview_prep/js/voice.js`.
- `speakCurrentQuestion()` and `beginListening()` re-enter fallback text mode when TTS/STT are not supported.
- `docs/MANUAL_VOICE_TEST.md` notes real Chrome/browser verification for camera, mic, permission, and TTS/STT fallback conditions.

---

## 5. Voice and browser APIs

### 5.1 speechSynthesis usage

Implementation: `/home/parshav/interview_prep/js/voice.js`.

- `BrowserTextToSpeechProvider` checks `window.speechSynthesis` and `window.SpeechSynthesisUtterance`.
- `waitForVoices()` waits for system voices to load before speaking.
- `speak(text, {onStart, onEnd, onError})` creates a `SpeechSynthesisUtterance`, selects an English voice, sets `utterance.rate` based on text length, and calls `this.synthesis.speak(utterance)`. It delays `onEnd` by `SPEECH_TAIL_DELAY_MS = 500` to prevent abrupt transitions.
- `stop()` cancels any in-flight speech.

### 5.2 SpeechRecognition/webkitSpeechRecognition usage

Implementation: `/home/parshav/interview_prep/js/voice.js`.

- `BrowserSpeechToTextProvider` chooses `window.SpeechRecognition || window.webkitSpeechRecognition`.
- `start({onInterim, onFinal, onStart, onEnd, onError})` sets `continuous = true`, `interimResults = true`, `lang = 'en-US'`.
- It ignores partial results while TTS is speaking.
- It discards echoed transcript if it matches `state.remoteQuestion` through `isQuestionEcho` in `/home/parshav/interview_prep/js/app.js`.
- It surfaces per-error messaging for mic permission denial and service errors.

### 5.3 Silence detection logic and thresholds

- `VOICE_SILENCE_TIMEOUT_MS = 30000` and `MAX_SILENCE_TIMEOUT_MS = 60000` in `/home/parshav/interview_prep/js/app.js`.
- `scheduleAnswerSubmission()` waits for silence after the user stops speaking.
- When the transcript is empty, it shows a silence prompt then calls `handleSilenceSkip()` after the longer max timeout.
- This is intentionally biased toward auto-submission and prompt fallback rather than endless waiting.

### 5.4 Media permissions handling

- `requestInterviewMedia()`: `getUserMedia({ video: true, audio: true })`.
- `requestInterviewCamera()`: `getUserMedia({ video: true, audio: false })`.
- `requestInterviewMicrophone()`: `getUserMedia({ video: false, audio: true })`.
- Permission failures are surfaced to the user via `showToast(...)` and a microphone error state.
- `docs/MANUAL_VOICE_TEST.md` explicitly calls out permission-denied scenarios.

### 5.5 What happens when TTS/STT is unavailable

- `BrowserTextToSpeechProvider.available` and `BrowserSpeechToTextProvider.available` gate the feature.
- `speakCurrentQuestion()` falls back to text-only mode and disabled TTS flows when unsupported.
- `beginListening()` sets `sttFallback = true` and shows a manual text answer editor.
- The app blocks neither the interview nor the result flow when voice features are absent.

### 5.6 Known browser-specific bugs or limitations

- Browser speech is not standardized across all browsers; the code uses `webkitSpeechRecognition` fallback.
- `speechSynthesis` voices sometimes load asynchronously; `waitForVoices()` addresses that race.
- Many browsers require HTTPS or localhost to allow microphone/camera access (`secure context` requirement).
- `SpeechRecognition` may stop unexpectedly; the code handles `onend` and restarts listening if the state is still valid.
- `docs/MANUAL_VOICE_TEST.md` states real hardware verification is still necessary because browser permissions and audio devices vary by platform.

---

## 6. Security and deployment

### 6.1 Environment variables from `.env.example` and code

Source: `/home/parshav/interview_prep/backend/.env.example` and `/home/parshav/interview_prep/backend/app/core/config.py`.

| Variable | Default/usage | Required in prod? | Source |
|---|---|---:|---|
| `APP_ENV` | `development` | Yes | `.env.example` |
| `DATABASE_URL` | `******HOST:5432/DATABASE` | Yes | `.env.example` |
| `JWT_SECRET` | `replace-with-a-long-random-secret` | Yes, non-default | `.env.example` |
| `JWT_ALGORITHM` | `HS256` | Usually | `.env.example` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Usually | `.env.example` |
| `CORS_ORIGINS` | `[...]` list | Yes, explicit | `.env.example` |
| `MAX_RESUME_SIZE_BYTES` | `10485760` | Yes | `.env.example` |
| `STORAGE_ENDPOINT` | `http://storage:9000` | Only if S3/MinIO | `.env.example` |
| `STORAGE_BUCKET` | `interviewai-private` | Only if S3/MinIO | `.env.example` |
| `STORAGE_ACCESS_KEY` | `change-me` | Only if S3/MinIO | `.env.example` |
| `STORAGE_SECRET_KEY` | `change-me` | Only if S3/MinIO | `.env.example` |
| `LLM_API_KEY` | empty | Depends | `.env.example` |
| `LLM_PROVIDER` | `huggingface` | Yes | `.env.example` |
| `LLM_BASE_URL` | empty | For `qwen_remote` | `.env.example` |
| `LLM_MODEL` | `Qwen/Qwen3-8B` | Yes | `.env.example` |
| `LLM_TIMEOUT_SECONDS` | `120` | Usually | `.env.example` |
| `LLM_MAX_TOKENS` | `1000` | Usually | `.env.example` |
| `LLM_TEMPERATURE` | `0.7` | Usually | `.env.example` |
| `HF_TOKEN` | empty | If HuggingFace path used | `.env.example` |
| `HF_BASE_URL` | `https://router.huggingface.co` | If HF path used | `.env.example` |
| `HF_MODEL` | `Qwen/Qwen3-4B-Instruct-2507:fastest` | If HF path used | `.env.example` |
| `SPEECH_API_KEY` | empty | Unknown / not currently used | `.env.example` |
| `TTS_API_KEY` | empty | Unknown / not currently used | `.env.example` |
| `AUDIO_RETENTION_DAYS` | `7` | Unknown | `.env.example` |
| `MAX_INTERVIEW_QUESTIONS` | `10` | Usually | `.env.example` |
| `RAZORPAY_KEY_ID` | `rzp_test_...` | If payments live | `.env.example` |
| `RAZORPAY_KEY_SECRET` | `change-me` | If payments live | `.env.example` |
| `RAZORPAY_WEBHOOK_SECRET` | `change-me` | If payments live | `.env.example` |

### 6.2 Secrets required in production

From code and docs, production should require at minimum:

- `DATABASE_URL`
- `JWT_SECRET`
- `CORS_ORIGINS` (non-wildcard list)
- `LLM_API_KEY` or remote LLM keys
- `HF_TOKEN` / `HF_BASE_URL` if using HuggingFace
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`
- Storage credentials if object storage is enabled (`STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`)

`UNKNOWN`: which of these are required for the current production environment; verify by reading the actual deployment environment and secrets manager config. Exact file to check: `/home/parshav/interview_prep/render.yaml` and the hosting provider config.

### 6.3 Docker Compose services, ports, volumes, health checks

File: `/home/parshav/interview_prep/backend/docker-compose.yml`

- `backend` service:
  - container port `8002:8002`
  - `env_file: .env`
  - depends_on `postgres` and `storage`
- `postgres` service:
  - image `postgres:16-alpine`
  - port `5432:5432`
  - mount `postgres_data:/var/lib/postgresql/data`
  - health check: `pg_isready -U interviewai -d interviewai`
- `storage` service:
  - image `quay.io/minio/minio:...`
  - ports `9000:9000` and `9001:9001`
  - mount `storage_data:/data`

### 6.4 Production gaps and risky defaults

From code/docs, likely gaps include:

- No HTTPS/TLS termination is configured in the app itself; this is expected to be handled by the host/load balancer.
- `render.yaml` sets `CORS_ORIGINS: "*"`, which violates production safety rules in `/home/parshav/interview_prep/backend/app/core/config.py` (`require_production_secret` rejects wildcard values).
- `backend/README.md` explicitly warns that process-local rate limiting is not enough for multi-instance production. This is a deployment gap.
- No Redis/shared-state implementation for rate limiting or session coordination.
- JWT secret is defaulted to a development value; app config rejects the default only in production.
- Resume storage is private by default, but there are no explicit file encryption-at-rest requirements or retention automation beyond `AUDIO_RETENTION_DAYS`.
- The code does not enforce a strict file-type / MIME verification beyond extension + content-type matching and does not scan for malware.
- `backend/app/api/voice.py` uses deterministic local audio adapters; no real external provider credentials are wired in the current code path.

### 6.5 Resume file privacy and storage security

- `PrivateStorage` is intentionally private and does not expose public URLs; created keys are non-predictable UUIDs.
- `admin_user` routes can download resumes by direct storage key, but the access is limited to admin-only users.
- File keys are generated in `PrivateStorage.create_key()` as `uploads/{user_id}/{uuid4()}{extension.lower()}`.
- `resume_payload_for_user()` in `/home/parshav/interview_prep/backend/app/api/admin.py` checks file existence before exposing a public-ish URL.
- In local mode it writes to `.private_uploads` under the repo root; in production it writes to MinIO/S3.

### 6.6 Security risks or unsafe defaults

- `render.yaml` currently sets `CORS_ORIGINS: "*"` even though the code will reject it in production.
- `backend/app/api/voice.py` is a deterministic placeholder; it does not validate audio or protect against oversized or malformed file uploads.
- `authentication required` handling is present, but there is no evidence of brute-force lockout or token revocation beyond session end on logout.
- Some admin and user data endpoints return raw IDs and metadata without additional sanitization beyond the core auth/role checks.
- `AnalyticsEventCreate` strips only several keys from payload metadata and could still leak PII if a bad client sends other keys.

---

## 7. Tests and quality

### 7.1 Test frameworks and commands

- Backend: pytest via `/home/parshav/interview_prep/backend/tests/`
- Frontend/e2e: Playwright via `/home/parshav/interview_prep/e2e/interview.spec.js` and `package.json`
- Validation commands from `/home/parshav/interview_prep/backend/README.md` and root README:

```bash
cd backend && .venv/bin/pytest -q
cd .. && find . -path './backend/.venv' -prune -o -path './node_modules' -prune -o -name '*.js' -print0 | xargs -0 -n1 node --check
npm install
npx playwright install chromium
npm run e2e
```

### 7.2 Test coverage areas

- Auth/security and JWT config: `/home/parshav/interview_prep/backend/tests/test_auth.py`
- Interview flow/ownership/admin route checks: `/home/parshav/interview_prep/backend/tests/test_interviews.py`
- Payment order verification + webhooks: `/home/parshav/interview_prep/backend/tests/test_payments.py`
- Resume upload and validation: `/home/parshav/interview_prep/backend/tests/test_resumes.py`
- LLM provider and structured parsing tests: `/home/parshav/interview_prep/backend/tests/test_llm_provider.py`, `/home/parshav/interview_prep/backend/tests/test_huggingface_provider.py`, `/home/parshav/interview_prep/backend/tests/test_structured_llm.py`
- Misc backend tests: `test_jobs.py`, `test_storage.py`, `test_analytics.py`

### 7.3 Flaky or missing coverage

- No explicit browser-unit tests for `js/app.js` beyond the Playwright E2E flow.
- No end-to-end test for admin resume/media bundle download.
- No thorough rate-limit or concurrency tests around payment verification and credit debits.
- No DB migration rollback test or multi-database compatibility check.
- LLM provider failure and network timeout are touched, but real external provider integration and internet/network failure resiliency are not deeply covered.
- Frontend accessibility tests are absent.

### 7.4 Linting, formatting, type checking

- No explicit ESLint or Prettier configuration found in root repo.
- No TypeScript configuration found; the frontend is plain JS.
- No `pyright`/`mypy` config found in `backend`.
- `node --check` is used as the lightweight syntax gate for JS files.

---

## 8. Current issues

### 8.1 TODO/FIXME/HACK markers

Search result: none found in the repo for `TODO|FIXME|HACK|XXX|BUG|NOTE` across app code after scanning `/home/parshav/interview_prep`.

### 8.2 Dead code / duplication / large files

- `/home/parshav/interview_prep/js/app.js` is a large monolith with state, rendering, voice orchestration, and network code all in one file.
- `interviews.py` is long and handles multiple responsibilities: question generation, evaluation, scoring, skip logic, final feedback, and endpoint orchestration.
- There is repeated logic for final feedback generation, and multiple finalization branches in one file.
- `app/api/auth.py` and `app/api/dependencies.py` are compact but there is a small risk of mixing registration/session logic with low-level token handling.

### 8.3 Performance bottlenecks

- `classify_answer` and `classify_answer_quality` are intentionally simple but can be CPU-light.
- Large LLM prompts are truncated at `context[:40000]` and `text[:30000]`, which is reasonable but not enough to guarantee stable output on large resumes.
- No background job queue or async worker separation; final feedback generation is generated inline per request.
- `get_settings` is cached but this app is not using a separate Redis or worker architecture.

### 8.4 Accessibility concerns

- The app uses custom button/link styling but does not appear to include a full accessibility audit for keyboard focus, contrast, or screen-reader semantics.
- `admin.js` and `app.js` render a lot of content via `innerHTML`; this is a maintainability risk and may be weaker for accessibility than semantic DOM updates.
- Speech and microphone instructions are present, but there are no explicit ARIA announcements for voice state transitions.

### 8.5 Maintainability risks

- The frontend and backend are tightly coupled through a single file and implicit API assumptions.
- `MockLLMProvider` is production-safe only in development; it could mask missing real provider configuration.
- `render.yaml` shows `CORS_ORIGINS: "*"`, which is inconsistent with prod safety rules.
- Voice and interview flows are implementation-heavy and risk drift with changing browser APIs.

---

## 9. Recommended next changes

### 9.1 Quick wins (low effort, high value)

1. Production hardening around secrets and CORS
   - Exact likely files: `/home/parshav/interview_prep/backend/app/core/config.py`, `/home/parshav/interview_prep/render.yaml`, `/home/parshav/interview_prep/backend/.env.example`
   - Reason: block insecure defaults and align deployment config with production rules.

2. Add a shared, centralized API client and theming cleanup
   - Exact likely files: `/home/parshav/interview_prep/js/api.js`, `/home/parshav/interview_prep/js/app.js`, `/home/parshav/interview_prep/css/styles.css`
   - Reason: reduce duplication and make auth/response handling more consistent.

3. Add alerting for voice fallback and mic permission status
   - Exact likely files: `/home/parshav/interview_prep/js/voice.js`, `/home/parshav/interview_prep/js/app.js`
   - Reason: capture the most common user-facing failure path in production.

### 9.2 Larger refactors (higher effort)

1. Split the frontend app into modules and a proper router/state layer
   - Exact likely files: `/home/parshav/interview_prep/js/app.js`, `/home/parshav/interview_prep/index.html`, `/home/parshav/interview_prep/css/styles.css`
   - Reason: current code is monolithic and hard to maintain.

2. Separate background job processing for final feedback generation and LLM orchestration
   - Exact likely files: `/home/parshav/interview_prep/backend/app/api/interviews.py`, `/home/parshav/interview_prep/backend/app/services/llm/*.py`
   - Reason: LLM calls currently block the API request path and make interview UX fragile.

3. Move from local in-memory rate limiting to shared state (Redis) and stronger auth/session controls
   - Exact likely files: `/home/parshav/interview_prep/backend/app/middleware/llm_rate_limit.py`, `/home/parshav/interview_prep/backend/app/api/dependencies.py`, `/home/parshav/interview_prep/backend/app/core/security.py`
   - Reason: required for real multi-instance production safety.

---

## 10. Questions for the product owner

- What are the top goals: bug fixes, voice reliability, UI polish, payments, deployment, admin, security, or performance?
- What is currently broken or annoying in the app for the users?
- Who are the target users, and what browsers/devices are they likely to use?
- Is Razorpay currently in test mode or live mode?
- Can we change DB schema or API contracts, or do we need backward compatibility?
- What must absolutely not break in the current release?
- What is the target deadline / release window?
- Do you need a production-ready deployment or an MVP that is easier to iterate on?
- Are admin-only flows expected to be internal-only or shared with support roles?
- Is secure and compliant handling of resume/audio content a hard requirement before launch?

## Top 10 unknowns I need answered before coding

1. What is the exact production deployment model: Render-only, Docker on another host, or both?  
   Verify: `/home/parshav/interview_prep/render.yaml` and hosting provider settings.
2. Are we targeting live Razorpay payments or still test-mode only?  
   Verify: search `RAZORPAY_` usage in `/home/parshav/interview_prep/backend/app`.
3. Is the voice interview intended to be browser-native only, or do we need real server-side speech providers?  
   Verify: `/home/parshav/interview_prep/backend/app/api/voice.py` and `/home/parshav/interview_prep/docs/MANUAL_VOICE_TEST.md`.
4. Are admin users expected to access raw resume/media downloads in production, or are those restricted to internal ops only?  
   Verify: `/home/parshav/interview_prep/backend/app/api/admin.py`.
5. What should happen when LLM provider calls fail: soft-fallback, retry, or hard error?  
   Verify: `/home/parshav/interview_prep/backend/app/services/llm/service.py` and `/home/parshav/interview_prep/backend/app/api/interviews.py`.
6. Are there any explicit browser support requirements (Chrome only, iOS Safari, mobile, etc.)?  
   Verify: `/home/parshav/interview_prep/docs/MANUAL_VOICE_TEST.md` and the Playwright config.
7. Is a database migration freeze required for release, or can we add/rename schema fields in place?  
   Verify: `/home/parshav/interview_prep/backend/migrations/versions/`.
8. Are resume uploads expected to remain private to each user, and how long should objects be stored?  
   Verify: `/home/parshav/interview_prep/backend/app/services/storage_service.py` and `/home/parshav/interview_prep/backend/.env.example` (`AUDIO_RETENTION_DAYS` only; no resume retention policy surfaced). 
9. What is the expected concurrency/scale target for live interviews and admin analytics?  
   Verify: not yet visible in code; requires product/ops input.
10. Are we allowed to refactor the monolithic frontend/state code, or do we need to preserve the current HTML/JS structure for release?  
   Verify: the current app structure in `/home/parshav/interview_prep/js/app.js` and `/home/parshav/interview_prep/index.html`.

