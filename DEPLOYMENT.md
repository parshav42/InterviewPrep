# InterviewAI Deployment

## Vercel frontend and Railway backend

Vercel serves the static workspace and admin pages. The browser sends requests and resume uploads directly to the Railway API. Railway runs FastAPI, PostgreSQL, and a private Ollama service for playbook embeddings. FastAPI calls Groq for chat completions. Separate Railway volumes keep uploaded resumes and downloaded embeddings models across redeployments.

1. Commit and push the deployment files to `main` on GitHub. Use Node.js 22 or newer and run `npm ci` from the repository root to install the Railway SDK. The Vercel build uses a separate static build command.
2. Create an empty Railway project. From the repository root, run `npx @railway/cli login` and `npx @railway/cli link`, then select that project and its production environment. In **Project Settings → Shared Variables**, set `JWT_SECRET`, `CORS_ORIGINS`, and `GROQ_API_KEY`. Generate the JWT secret with `openssl rand -hex 32` and enter it on Railway. For the initial backend deploy, use `[]` as the value of `CORS_ORIGINS`.
3. Run `npx @railway/cli config plan` from the repository root. The [Railway configuration](.railway/railway.ts) defines the API, PostgreSQL, private Ollama, and their persistent volumes. Review the plan and apply it with `npx @railway/cli config apply`. The API runs migrations during startup and listens on Railway's `PORT`. The Ollama image downloads `nomic-embed-text` into its model volume on the first start.
4. In the `api` service's **Settings → Networking → Public Networking**, add an HTTPS custom domain such as `api.example.com`. Keep `ollama` and PostgreSQL on the private network. Check `https://api.example.com/health` and `https://api.example.com/health/llm`. The second response should show `"provider":"groq"`, `"model":"openai/gpt-oss-120b"` and `"reachable":true`.
5. In Vercel, import the GitHub repository with **Other** as the framework preset and the repository root as the root directory. Add a frontend domain on the same site, such as `app.example.com`. Set `INTERVIEW_API_BASE=https://api.example.com/api` in Vercel. The API URL is public configuration. Keep database and provider credentials on Railway. [Vercel configuration](vercel.json)
6. Replace `[]` in Railway's shared `CORS_ORIGINS` with the exact frontend origin, such as `["https://app.example.com"]`, and set `AUTH_PUBLIC_URL=https://app.example.com`. Apply the staged changes to Railway. Open the Vercel site and test sign-in, resume upload, and a short interview. Use exact origins for any separate preview deployments.

The Railway configuration keeps one API replica because it uses a mounted upload volume and processes interview jobs in the API process. Setup starts with an empty PostgreSQL database. Keep a backup before migrating data from a local database or upload directory.

For the admin console, use the backend provider's shell and environment settings:

- **Render:** In the `interviewai-backend` service, open **Environment**, add `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD`, and redeploy. Open **Shell**, run `python scripts/seed.py`, then remove the two seed variables and redeploy or restart. Set `SEED_ADMIN_OLD_EMAIL` too if the existing account uses a different email.
- **Railway:** In the `api` service shell, set `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, and optionally `SEED_ADMIN_OLD_EMAIL`, then run `python scripts/seed.py`.

Render environment variables alone do not change the database; the seed script must run once. If your Render plan does not include Shell, you can run it from a trusted local machine using the Render PostgreSQL **external** connection string, if available. Install `backend/requirements.txt`, set `DATABASE_URL` to that connection string (use the `postgresql+psycopg://` scheme), set the `SEED_ADMIN_*` variables, and run `python3 backend/scripts/seed.py` from the repository root. Do not paste database or admin credentials into chat or commit them. Remove temporary seed variables from Render after use.

The script updates an existing admin account's email and password and revokes existing sessions; otherwise it creates the account. The normal startup command runs migrations and starts the API.

The Railway API also reads optional Razorpay credentials and the optional Brave Search key. If using Razorpay, set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` on Railway and set the webhook URL to the Railway API's `/api/payments/webhook` endpoint.

Use Vercel Pro or Enterprise for a commercial deployment. Railway charges for resource use, and Ollama's compute is a separate workload from the API. Check the applicable plans before provisioning services. [Vercel fair use](https://vercel.com/docs/limits/fair-use-guidelines) · [Railway pricing](https://docs.railway.com/pricing)

## Switch an existing Render backend to Groq

1. Create an API key in the Groq console. [Groq API keys](https://console.groq.com/keys)
2. In **Render → Backend service → Environment**, set `GROQ_API_KEY` and update `LLM_PROVIDER` to `groq`. Deploy the updated backend build with those settings. Set `GROQ_MODEL` only if you want to select a different Groq model. [Render environment variables](https://render.com/docs/configure-environment-variables)
3. Open `/health/llm` on the deployed backend and confirm `"reachable":true` for `openai/gpt-oss-120b`. This checks that the configured model appears in the model list for your key.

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
- `AUTH_EMAIL_PROVIDER=brevo`, `BREVO_API_KEY`, `AUTH_EMAIL_FROM`, and `AUTH_PUBLIC_URL` for email verification and password recovery
- `CORS_ORIGINS=["https://app.example.com"]`
- `LLM_PROVIDER=groq` and `GROQ_API_KEY` for the default GPT-OSS model
- `LLM_PROVIDER=verda|ollama|huggingface|qwen_remote|mock` to select an alternate provider
- `VERDA_INFERENCE_API_KEY` if selecting Verda
- `OLLAMA_BASE_URL` and `OLLAMA_MODEL` for Ollama. The configured model must be installed on the Ollama server the backend can reach.
- `HF_TOKEN` for Hugging Face, or `LLM_BASE_URL` and `LLM_API_KEY` as applicable for a remote Qwen gateway
- `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, and `STORAGE_BUCKET`

Never commit real values.

## Authentication rollout

1. **Migrate the database and deploy together.** Back up the database and run `alembic upgrade head` from `backend/`. The OTP migration adds `email_verification_challenges` and preserves existing account and practice records. Deploy the matching API and frontend together.
2. **Test cookies on the real hosting layout.** Use HTTPS and `APP_ENV=production`. The API sets a host-only `Secure`, `HttpOnly`, `SameSite=Lax` session cookie by default. Serve the UI and API from the same origin or HTTPS subdomains of the same site. The default Vercel and Railway domains are cross-site. `AUTH_COOKIE_SAMESITE=none` can be used with a secure cookie and an exact frontend CORS origin, but third-party cookie blocking can still prevent sign-in. Confirm sign-in, refresh, logout, and a protected write from each deployed frontend origin. Behind a reverse proxy, configure Uvicorn to accept forwarded headers from the trusted proxy addresses using `FORWARDED_ALLOW_IPS`. Check that rate limits use the actual client address and ignore client-supplied forwarding headers.
3. **Configure Brevo on the backend.** Authenticate the sender domain, configure a transactional sender, and set `AUTH_EMAIL_PROVIDER=brevo`, `AUTH_EMAIL_FROM` (for example, `InterviewAI <accounts@example.com>`), `BREVO_API_KEY`, and `AUTH_PUBLIC_URL` (the public HTTPS frontend origin). Keep the API key in Render or Railway backend secrets. OTP mail uses the Brevo HTTPS API on port 443 with a branded HTML body. Password recovery uses a plain-text body. [Brevo transactional email setup](https://developers.brevo.com/docs/send-a-transactional-email) · [Render email networking](https://render.com/articles/can-i-send-email-over-smtp-from-render)
4. **Verify the production flow in staging.** Register with a real inbox and confirm the code opens the dashboard. Check the five-minute expiration, 60-second resend cooldown, and five-attempt limit. Confirm password recovery and administrator MFA for existing users. Production requires verification for registered accounts. Existing unverified users can enter their password on the sign-in page to reach the verification screen and request a code. If mail does not arrive, check the Brevo transactional logs and sanitized backend delivery failures. Recipients can retry after the displayed cooldown. Keep email bodies, OTPs, and authentication request bodies out of logs.
5. **Pilot administrator MFA.** Generate a Fernet key and store it securely as `AUTH_TOTP_ENCRYPTION_KEY` across API instances. Keep a secure backup of that key. Administrators can enroll from **Account security** and test sign-in with their authenticator. Establish administrator recovery and verify a second administrator can sign in before setting `AUTH_REQUIRE_ADMIN_MFA=true`. This setting gates administrator endpoints on MFA and prevents required administrators from disabling it. The application does not issue backup codes.
6. **Run a Razorpay sandbox checkout.** Verify checkout and the resulting credit balance under the deployed CSP. The script policy allows the Razorpay checkout host and removes inline scripts and eval. The stylesheet policy still permits inline styling used by the UI and checkout.

`AUTH_EMAIL_PROVIDER=disabled` supports local development without email. Production signup and resend return `503` if any required Brevo setting is missing or invalid. The backend logs the setting names. The `resend` provider setting is available for legacy password-reset delivery during the cutover.

#### Restore signup on Render

Open **interviewai-backend → Environment**. Add or update these variables, then select **Save, rebuild, and deploy**. Blueprint secret placeholders prompt when provisioning a new service. Supply them in the Environment page for an existing service. [Render environment variables](https://render.com/docs/configure-environment-variables)

| Variable | Value |
| --- | --- |
| `AUTH_EMAIL_PROVIDER` | `brevo` |
| `BREVO_API_KEY` | The actual Brevo API key, stored only in backend environment settings |
| `AUTH_EMAIL_FROM` | The Brevo-verified transactional sender, optionally with the display name `InterviewAI` |
| `AUTH_PUBLIC_URL` | `https://interviewai-backend-0hni.onrender.com` for the current site |

After deploy, use a real inbox to register and verify the code. If Brevo rejects mail, check the Render logs for `status` and `reason`. Resolve `sender_verification` in Brevo's sender settings. For `ip_authorization`, review the service's outbound IP ranges and Brevo's authorized-IP settings. `network_error` indicates a transport failure. Request a fresh code from the verification screen or submit signup again with the original password after the resend cooldown. [Brevo IP authorization](https://developers.brevo.com/docs/ip-security)

### Voice path

Interview setup offers English and Hindi. The browser records the full answer after question playback. Browser speech recognition and Vosk provide optional drafts. The backend decodes the complete answer to 16 kHz mono and sends it to Groq Whisper for final transcription. Long clips use lossless FLAC. If final transcription fails or needs review, the candidate can retry the saved recording or edit the draft. The backend Docker image includes eSpeak NG, FFmpeg, and checksum-verified Vosk models for both languages. [Groq speech-to-text API](https://console.groq.com/docs/speech-to-text)

Set `ELEVENLABS_API_KEY` and the voice IDs in the Render or Railway backend service environment, then redeploy. For local development, set them in `backend/.env`. Each new interview uses the voice for its interview type and keeps it when resumed. The setup screen shows the voice assigned to the selected type. If its voice ID or the API key is missing, the interview uses the default voice. [Render environment variables](https://render.com/docs/configure-environment-variables) · [ElevenLabs voices](https://elevenlabs.io/app/voice-library)

| Interview type | Interviewer | Voice ID variable |
| --- | --- | --- |
| Technical | Sudhir | `ELEVENLABS_VOICE_ID_SUDHIR` |
| HR | Omkar | `ELEVENLABS_VOICE_ID_OMKAR` |
| Behavioral | Sammrudhi | `ELEVENLABS_VOICE_ID_SAMMRUDHI` |
| Mixed | Purva | `ELEVENLABS_VOICE_ID_PURVA` |
| Default | Satish Khoche | `ELEVENLABS_VOICE_ID` |

The default model is `eleven_flash_v2_5` and `ELEVENLABS_MODEL_ID` can override it. The backend sends spoken interview text to ElevenLabs and uses eSpeak NG if the request fails. [ElevenLabs text-to-speech API](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

**Local testing:** Set `GROQ_API_KEY`, `GROQ_TRANSCRIPTION_ENABLED=true`, and `GROQ_TRANSCRIPTION_MODEL=whisper-large-v3` in `backend/.env`. Install FFmpeg and follow the local startup and browser checklist. The app offers text input when final transcription is disabled. [Local startup](README.md#run-locally) · [Manual voice verification](docs/MANUAL_VOICE_TEST.md)

**Render:** After local verification, open **interviewai-backend → Environment** and confirm the same three settings. The Blueprint includes both non-secret transcription settings. Deploy the backend and serve the matching frontend build. If Vercel serves the frontend, deploy that build there as well. Check `/health/voice` for `{"recorded_transcription":"groq","model":"whisper-large-v3"}`, then complete a spoken English and Hindi answer over HTTPS. The health endpoint reports configuration. The spoken check verifies the upstream key and model access. [Render environment variables](https://render.com/docs/configure-environment-variables)

Set `GROQ_TRANSCRIPTION_MODEL=whisper-large-v3-turbo` to compare the alternative on the same recordings. `VOICE_ANSWER_SILENCE_MS` sets the initial pause threshold from 1500 to 2000 milliseconds and defaults to 1850. The browser gives longer turns and candidates who resume after a pause extra time. `GROQ_TRANSCRIPTION_TIMEOUT_SECONDS` defaults to eight seconds per attempt for shorter clips and increases with recording length. Voice diagnostics include `voice_transcription` for the request and decode path and `whisper_request` for each upstream attempt. [Groq speech-to-text options](https://console.groq.com/docs/speech-to-text#using-the-api)

## Guest mode and product analytics

Apply the `guest_product_analytics` migration before serving the matching API and frontend. From the `backend/` directory, with `DATABASE_URL` pointing to the intended database, run `python -m alembic upgrade head`. The Docker startup script runs this command automatically. Back up the database first. The migration preserves existing accounts and interviews, allows guest identities with no mail or password, and adds consent, event, and product-feedback fields.

On Render, set any overrides in **interviewai-backend → Environment** and release the backend and frontend together. Use the same HTTPS cookie and CORS setup as registered sessions. Keep forwarded client addresses restricted to trusted proxies so per-address limits see the intended client address. No extra service or analytics vendor is required.

| Setting | Default | Purpose |
| --- | ---: | --- |
| `GUEST_FREE_INTERVIEWS` | 1 | Credits assigned when a guest is created |
| `GUEST_SESSION_DAYS` | 7 | Lifetime of the guest's browser session |
| `GUEST_SIGNUPS_PER_IP_PER_DAY` | 5 | Daily signup ceiling per address |
| `GUEST_SIGNUPS_PER_DAY` | 100 | Site-wide daily guest signup ceiling |
| `GUEST_MAX_INTERVIEW_MINUTES` | 15 | Maximum configured guest interview duration |
| `GUEST_MAX_INTERVIEW_QUESTIONS` | 6 | Maximum guest question count |
| `ANALYTICS_COOKIE_DAYS` | 180 | Lifetime of the separate analytics browser cookie |

The same credit transaction protects each interview start, including concurrent requests. Guest controls also limit resume uploads and review retries, interview drafts, speech uploads and previews, and playback requests. Guest voice requests require owned interview content and individual spoken answers can be up to two minutes. A converted account keeps the same practice records and receives the regular starting allocation with guest credits counted toward it. Existing email verification rules apply when the guest becomes a registered user.

The app collects product activity after the browser opts in through **Privacy and analytics**. Withdrawal removes the browser's tracked events and disables further collection with that identifier. Product events record timestamps, a random browser identifier, coarse device and role categories, durations, and controlled errors. The admin report uses opted-in activity for visits, active users, interview outcomes, and guest conversion. Account counts, submitted ratings, and provider usage are operational totals. A resumable interview can be recorded as a departure, and the abandonment metric counts uncompleted departures or expired sessions as of the selected range. A later completion changes the rate in ranges that include that completion.

The existing admin dashboard at `/admin` includes date filters using UTC, CSV export of aggregate metrics, and a separate, protected view of optional feedback comments and contact addresses. Voice failure rates describe final server speech requests. Provider usage and cost estimates use recorded provider operations and available rate settings. Set `LLM_INPUT_COST_PER_1M`, `LLM_OUTPUT_COST_PER_1M`, `STT_COST_PER_AUDIO_MINUTE`, and `TTS_COST_PER_1000_CHARACTERS` in USD for the providers you use. Provider invoices may include retries or usage that these estimates do not capture.

Before rollout, locally try the guest flow with optional analytics off and on. Upload a resume, complete a practice interview, confirm a second start needs an account, and convert the guest. Verify the interview is still in History after signing back in. Sign in as an administrator, apply a date filter, and check the CSV for aggregate values. The backend and browser suites cover these flows.

### Files changed for guest mode and product analytics

- Browser workspace — `index.html`, `css/workspace.css`, `js/api.js`, `js/app.js`, `js/voice.js`.
- Admin interface — `admin.html`, `admin.js`, `css/styles.css`, `backend/app/api/admin.py`.
- API — `backend/app/api/analytics.py`, `auth.py`, `dependencies.py`, `interviews.py`, `jobs.py`, `payments.py`, `resumes.py`, `users.py`, and `voice.py` in the same directory.
- Configuration and data — `backend/.env.example`, `backend/app/core/auth_rate_limit.py`, `config.py`, `sessions.py`, `backend/app/db/models/domain.py`, `user.py`, `backend/app/schemas/auth.py`, `domain.py`, and `backend/migrations/versions/guest_product_analytics.py`.
- Services — `backend/app/services/credit_service.py`, `product_analytics.py`, `product_reports.py`, and `voice_service.py`.
- Verification and documentation — `backend/tests/test_analytics.py`, `backend/tests/test_guest_product.py`, `e2e/interview.spec.js`, `README.md`, and `DEPLOYMENT.md`.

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

Start an interview in Chrome and then in Brave. Allow the microphone and verify the welcome and question play. If the browser asks for a playback gesture, select **Repeat question**. Speak an answer and pause for about two seconds. Confirm the answer submits automatically, the next question plays, and final feedback renders. Repeat with microphone permission denied and confirm you can type an answer. [Voice verification checklist](docs/MANUAL_VOICE_TEST.md)

## Rollback

```bash
docker compose -f backend/docker-compose.yml down
git checkout <known-good-release>
docker compose -f backend/docker-compose.yml up --build -d
```

Restore the database from the latest verified backup if a migration rollback is required. Do not downgrade production schemas by deleting migration rows.
