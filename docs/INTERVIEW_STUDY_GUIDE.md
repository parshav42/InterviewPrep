# InterviewAI code walkthrough and interview preparation

InterviewAI is a browser app for practicing job interviews. A candidate signs in, uploads a resume, sets a target role, and answers questions by voice or text. The app saves each answer, adapts later questions, and shows a performance review. The browser uses plain JavaScript. FastAPI handles HTTP and WebSocket requests, SQLAlchemy reads and writes application data, private storage holds the uploaded files, and configurable providers handle AI and speech.

**A 30-second explanation you can practice**

> InterviewAI is a mock interview app that adapts questions to a candidate’s resume and target role. The browser manages the interview screen, speech, and input. The FastAPI backend manages sessions, credits, questions, and answers. It starts with ready-made questions so the candidate can begin immediately, prepares personalized questions in the background, and grades saved answers separately. If question generation is slow or unavailable, it can continue with a prepared or built-in question.

For each feature, practice explaining five things out loud. Name the browser function, the endpoint, the safety or validation checks, the data that changes, and the behavior when something fails. If you are asked what you personally built, use an example from work you actually did and explain one decision you made.

## 1. Start with main.py

Open [backend/app/main.py](../backend/app/main.py) beside this guide. Uvicorn loads it with `app.main:app`. The part before the colon is the Python module. The part after it is the `FastAPI` object inside that module.

| Lines | What happens | What to say in an interview |
| --- | --- | --- |
| 1–15 | Imports FastAPI types and handlers, file responses, static-file and CORS support, SQL text, routers, settings, the database engine, and health-check providers. | The imports tell you which pieces the entry point assembles. |
| 17–21 | Loads cached settings. Selects `/app` if `/app/index.html` exists, otherwise uses the repo root relative to the Python file. Creates the application and mounts the CSS and JavaScript directories. | The backend can serve the browser UI and API from the same origin. A static mount serves a directory under a URL prefix. |
| 22–25 | Installs CORS middleware with configured origins, credential support, permitted methods and headers, and browser access to the `Retry-After` response header. | CORS governs browser cross-origin access. A different port counts as a different origin. Private routes still check the session and, for writes, CSRF. |
| 26–34 | Registers the auth, user, resume, job, interview, analytics, admin, voice, and payment routers. The payment prefix is supplied here. Most other routers declare their own prefix. | A router groups related endpoints. To find the code for an answer, follow `interviews.router` into `api/interviews.py`. |
| 37–41 | Handles invalid requests. Auth endpoints return a generic HTTP 422 message. Other paths use FastAPI’s validation handler. | FastAPI validates declared request inputs and returns 422 when they are invalid. This handler changes the auth error body. |
| 44–69 | Runs `call_next` and adds headers to the HTTP response. `nosniff` protects content-type handling, frame headers restrict embedding, referrer policy limits referrer disclosure, and the CSP restricts content sources. API responses get `no-store` and production responses get HSTS. | Middleware is shared request and response logic. Here the headers are set on the way back to the browser. |
| 72–75 | On startup, creates missing tables from SQLAlchemy metadata only for development with a SQLite URL. | `create_all()` can initialize fresh local tables. Alembic applies versioned changes to existing databases. |
| 78–88 | `/health` opens a DB connection and executes `SELECT 1`. `/health/voice` reports the configured recorded speech path based on Groq transcription availability. | The database check verifies a query can run. The voice endpoint selects a provider label from configuration and does not test a real recording. |
| 91–109, 134–141 | Returns the favicon, app HTML, admin HTML, and admin script with `FileResponse`. `include_in_schema=False` keeps UI routes out of OpenAPI. | Loading the admin page serves a static shell. Admin data routes independently enforce permissions. |
| 112–131 | Awaits LLM health and returns the provider, configuration flag, reachability flag, and status. Groq and Verda also return the configured model name. | An unavailable provider is represented by a field in the response. This handler returns its dictionary with the usual HTTP success status. |

**Python and FastAPI syntax you will see next**

- `@router.post("/upload")` associates a function with an HTTP method and path. The router’s prefix adds `/api/resumes` in this case.
- `Annotated[User, Depends(current_user)]` means FastAPI runs a dependency and passes the resolved user into the function. `Depends(get_db)` supplies the SQLAlchemy session.
- A Pydantic request model checks and parses input. A Pydantic response model describes and serializes output. A SQLAlchemy model describes persisted rows and relationships.
- `await` lets an async function wait for an async operation, such as an LLM HTTP call. The database library here uses synchronous sessions. Voice routes explicitly move some blocking decoding and synthesis calls to the thread pool.
- `yield db` in `get_db()` gives the request its session. The `finally` block closes it. Route or service code decides where to commit changes.
- `db.flush()` sends pending SQL so generated values or constraints can take effect within the transaction. `db.commit()` makes the transaction durable. `db.refresh(obj)` reloads the object from the database.

Read [dependencies.py](../backend/app/api/dependencies.py), [database.py](../backend/app/db/database.py), and the three files in [schemas](../backend/app/schemas) next.

## 2. Follow a sign-in request

1. `submitAuth()` collects form values and calls `authApi.login()`. The shared `apiResponse()` builds the URL, sends JSON and uses `credentials: 'include'`. [Frontend form](../js/app.js#L1573) · [API client](../js/api.js#L52)
2. `login()` normalizes the email, applies database-backed attempt limits, checks the Argon2 password, and enforces verification or TOTP when applicable. Successful authentication calls `start_session()`. [Auth router](../backend/app/api/auth.py#L63)
3. `start_session()` generates an opaque random token, stores its digest and expiry in `UserSession`, and sets an HttpOnly cookie. The JSON response includes the user and a CSRF token, which the browser API module holds in memory. [Sessions](../backend/app/core/sessions.py#L87) · [Frontend API client](../js/api.js#L23)
4. For a protected call, `current_user` resolves through `current_session`. `read_session()` checks the digest, expiry, revocation, and active-user status. For an authenticated write it checks the origin and CSRF header. Feature queries then use the authenticated user’s ID to select their rows. [Session checks](../backend/app/core/sessions.py#L56) · [Dependencies](../backend/app/api/dependencies.py)
5. Reloading the page calls `GET /api/auth/session` to restore the user and CSRF value. Logout ends the session in the database and clears the cookie. Password reset revokes the user’s active sessions, and MFA changes issue a new session after revocation. [Browser initialization](../js/app.js#L1944) · [Auth router](../backend/app/api/auth.py)

**Practice answer**

“The cookie proves which session the browser has. The CSRF header helps the server verify an authenticated write. The server can revoke a session by marking its database row ended. The `JWT_SECRET` setting is used in keyed operations here, and active browser sign-in uses opaque database-backed sessions.”

Also trace account creation, which grants five interview credits on new accounts, and the verification and recovery email paths, which use expiring single-use action tokens. [Auth router](../backend/app/api/auth.py) · [Email service](../backend/app/services/auth_email.py) · [Credit service](../backend/app/services/credit_service.py)

## 3. Follow a resume from file to review

1. `handleFile()` sends the selected file with `resumeApi.upload()` as multipart form data to `POST /api/resumes/upload`. The backend validates file type and size, then extracts text. A PDF can go through OCR. The DOCX extractor walks paragraphs and nested table cells in document order. [Browser upload](../js/app.js#L1747) · [Upload endpoint](../backend/app/api/resumes.py#L104) · [Text extraction](../backend/app/services/resume_service.py)
2. The route creates basic suggestions from rules, creates a generated private storage key, stores the bytes with `PrivateStorage`, and commits the extracted text and profile in the `Resume` row. It tries to remove the stored object if the upload transaction fails. The first response includes a review status and suggestions the candidate can see immediately. [Upload endpoint](../backend/app/api/resumes.py#L104) · [Private storage](../backend/app/services/storage_service.py)
3. `prepare_resume()` asks the configured model for a structured candidate profile, merges useful fields with the locally parsed profile, and saves the result only if the row still belongs to that user, is active, and has the timestamp associated with this review attempt. It keeps basic suggestions on model failure or timeout. [Review worker](../backend/app/api/resumes.py#L58)
4. `watchResumeReview()` polls the saved resume. A candidate can request another AI review of a saved resume through `POST /api/resumes/{id}/review`. The route uses a database write to claim the row before starting a retry and suppresses duplicate in-progress reviews. [Browser review logic](../js/app.js#L267) · [Review retry endpoint](../backend/app/api/resumes.py#L166)

**Practice answer**

“The DB holds the fields the app needs to query, such as extracted text and review state. Private storage holds the original bytes. Separating those lets the app fetch a profile without pulling a PDF from storage. The early basic review keeps the page useful while model analysis runs.”

## 4. Follow a full interview

### Create and start

1. In `js/app.js`, `prepareInterview()` calls `create`, `start`, then `currentQuestion`. It passes the selected resume, interview format, difficulty, duration, and optional job context. `enterInterview()` stores the current question and renders the live view. [Browser setup](../js/app.js#L1788)
2. `create_interview()` verifies access to the resume and any supplied job, associates the saved target role and job description where applicable, and creates the interview. This is where to distinguish the interview setup flow from calling `POST /api/jobs` directly, which asks the model to analyze a nonempty description. [Interview creation](../backend/app/api/interviews.py#L167) · [Job creation](../backend/app/api/jobs.py#L20)
3. `start_interview()` claims the transition to `IN_PROGRESS`, deducts one interview credit, and saves the opening questions in the same transaction. A failed debit rolls the unit back and the endpoint returns HTTP 402 with the `no_credits` payload. Repeating a successful start can return the existing interview with its opening questions. [Interview start](../backend/app/api/interviews.py#L232) · [Credit service](../backend/app/services/credit_service.py#L23)
4. `prepare_interview_questions()` generates a batch after the opening round. It gets context from the saved interview, releases its DB session for inference, then reacquires the row before filling unoccupied slots. It filters near-duplicate question text with Jaccard similarity, the count of words in both sets divided by the count in either set. Built-in questions cover empty slots. [Batch preparation](../backend/app/api/interviews.py#L280) · [Question bank](../backend/app/services/interview_questions.py)

### Submit an answer

1. `submitVoiceAnswer()` is also used by typed answers. It sends the active question ID, answer text or skip flag, and time spent via `interviewApi.answer()`. The browser guards against overlapping submissions, then displays the next question or moves to results. [Browser answer handling](../js/app.js#L954) · [Answer schema](../backend/app/schemas/domain.py#L93)
2. `submit_answer()` locks the owned interview, verifies the question is active, checks the time limit, and decides whether the response is skipped or should be recorded. It uses lightweight rules for spoken answer quality and handles coding answers separately. If the question already has this user’s answer, it replays the saved result. [Answer endpoint](../backend/app/api/interviews.py#L546)
3. For an eligible answer with Groq configured and room for another question, the backend tries a time-limited live follow-up. It releases the interview lock before calling the model, then locks and checks the active turn again before saving. The draft must reference a detail from the answer and fit the planned answer mode. If a draft is unavailable or unsuitable, the backend can use a locally generated related question or retain the prepared question. [Live follow-up](../backend/app/api/interviews.py#L491) · [Follow-up validation](../backend/app/services/llm/structured_service.py)
4. The transaction persists the answer and the next question together. At the question cap it instead marks the session complete. The answer response can contain `next_question`, `feedback_pending`, or completion fields such as `is_complete`. The explicit end endpoint can also complete a session and schedule grading. [Response builder](../backend/app/api/interviews.py#L458) · [End endpoint](../backend/app/api/interviews.py#L669)

For example, the body of `POST /api/interviews/{id}/answer` could look like this. In a real request, use the question ID returned by the current-question endpoint.

```json
{
  "question_id": "11111111-1111-4111-8111-111111111111",
  "answer_text": "I added an index after checking the query plan and compared latency before and after.",
  "response_duration_seconds": 12,
  "skipped": false
}
```

`AnswerCreate` validates the field types. `submit_answer()` checks that the ID belongs to the active turn. `Answer` maps the submitted values to a persistent row. `AnswerResponse` describes what goes back to the browser, including whether grading is pending. These are four different jobs within a single request.

### Grade and show results

- `grade_interview()` finds ungraded, non-skipped answers and calls the structured model. It opens a new DB session to save each `Feedback` row after inference. Coding submissions are sent to the model for review as text. The code path here does not execute candidate code.
- After completion, `save_final_feedback()` builds an aggregate review. If model scoring or synthesis fails, the app can display a summary based on available scores or describe the unavailable analysis.
- `resultsFromApi()` polls the interview for final feedback and fetches per-answer evaluations separately. `get_interview()` can schedule grading again for a completed interview that is still missing its final review.

[Grading](../backend/app/api/interviews.py#L343) · [Final review](../backend/app/api/interviews.py#L404) · [Browser results](../js/app.js#L543)

**Practice answer**

“We committed a usable opening round before depending on model output. Starting, charging, and creating the openings share a transaction. The answer handler can return the next question while a background task grades the saved answer. The short live follow-up timeout protects the latency of the candidate’s next turn.”

## 5. Understand the LLM and retrieval layers

| Part | What to follow |
| --- | --- |
| Provider selection | `get_llm_service()` selects an adapter from `LLM_PROVIDER`. The default setting is Groq, and tests use the mock. Each adapter supplies a common result shape, including model text, token counts, provider, and latency. [Service](../backend/app/services/llm/service.py) · [Result contract](../backend/app/services/llm/base.py) |
| Structured operations | `get_structured_llm_service()` wires the selected raw adapter to the structured service and optional playbook and web search. The structured service builds prompts and validates output against Pydantic models for profiles, questions, answer evaluations, and final feedback. [Factory](../backend/app/services/llm/factory.py) · [Schemas](../backend/app/schemas/ai.py) |
| Two different retries | `LLMService.generate()` retries selected transient provider errors when callers use that wrapper. The structured factory passes the adapter directly, so the structured path uses its own invalid-output retry in `_structured()`, with up to three generation attempts on parse or schema errors. The live follow-up uses one generation within the API’s timeout. [Wrapper](../backend/app/services/llm/service.py) · [Structured service](../backend/app/services/llm/structured_service.py) |
| Parsing and validation | `parse_structured()` can recover JSON from fenced or surrounding text, then validates with the specified Pydantic model. Type and range validation makes the response usable by the app. The team would need separate evidence to judge grading accuracy. [Parser](../backend/app/services/llm/structured.py) · [Schemas](../backend/app/schemas/ai.py) |
| Playbook retrieval | The playbook service splits the local PDF into passages, embeds the passages and preset queries with Ollama, saves the index, and ranks passages for a topic. The structured service inserts excerpts for tasks such as scoring or follow-up generation. This is retrieval-augmented generation, or RAG. The index contains playbook content. Candidate data comes from the interview context at request time. [Playbook service](../backend/app/services/interview_playbook.py) · [Index inputs](../native_info) |
| Optional public research | During prepared question generation the model may request a public topic. The backend screens the topic, uses supported public sources, and keeps a valid fallback question if lookup or revision fails. The public search service receives the screened topic. The LLM receives the interview context for personalization. [Search service](../backend/app/services/public_web_search.py) · [Question generation](../backend/app/services/llm/structured_service.py) |
| Usage and limits | `record_ai_usage()` saves result metadata, calculates an estimated cost from configured token prices, and commits the session. `check_llm_rate_limit()` counts recent usage rows at its call sites. [Usage](../backend/app/services/usage_service.py) · [Usage-based guard](../backend/app/middleware/llm_rate_limit.py) |

**Practice answer**

“Provider adapters isolate the upstream request format and response format. Our structured layer owns the application contract. It validates that scores and questions have the expected shape, then downstream code can apply business rules, such as whether a question belongs to the selected interview format.”

## 6. Understand voice and the browser

TTS means text to speech and STT means speech to text. The question and saved answer are text in the interview API. The voice feature provides ways to speak the question and produce that answer text.

| Stage | What the code does |
| --- | --- |
| Ask for media | `js/voice.js` provides camera and microphone helpers using browser media APIs. `js/app.js` stores the streams, handles permission errors, and stops tracks, audio, and listeners on cleanup. [Media helpers](../js/voice.js#L449) · [App cleanup](../js/app.js#L1155) |
| Speak a question | The browser TTS provider uses browser speech or server audio according to its settings and availability. The server can use ElevenLabs for authorized question or closing text and can generate a local WAV through eSpeak. [Browser provider](../js/voice.js#L13) · [Synthesis endpoint](../backend/app/api/voice.py#L199) |
| Listen | The browser can use Web Speech recognition or record microphone audio with `MediaRecorder`. The live Vosk path uses a WebSocket and an AudioWorklet that emits 16 kHz mono PCM chunks. [Browser speech and recording](../js/voice.js) · [AudioWorklet](../js/voice-processor.js) |
| Transcribe | The live endpoint checks origin and session before accepting audio and returns partial or final text. The recorded HTTP endpoint validates the upload, decodes it with FFmpeg as needed, and uses Groq speech when configured with local Vosk as a fallback. [Voice routes](../backend/app/api/voice.py) · [Speech providers](../backend/app/services/voice_service.py) |
| Advance | `js/app.js` manages speaking, listening, and processing states. The app tracks transcript drafts, suppresses question echoes, handles a pause, and submits the answer text through the normal interview endpoint. The user can switch to typed input. [Interview state and voice handling](../js/app.js#L599) |

When practicing this explanation, point out that Groq chat and Groq audio transcription are two separately configured operations. The browser’s timer and the server’s deadline checks also serve different purposes. The timer informs the UI, while the API checks whether a new answer arrived in time.

## 7. Explain the database, payments, and admin panel

### Database relationships

```mermaid
flowchart LR
    U[User] --> S[UserSession]
    U --> R[Resume]
    U --> J[Job]
    U --> I[Interview]
    R -. optional reference .-> I
    J -. optional reference .-> I
    I --> Q[InterviewQuestion]
    Q --> A[Answer]
    A --> F[Feedback]
    I --> FF[Final feedback JSON and overall score]
    U --> C[Credit balance]
    U --> T[CreditTransaction ledger entry]
    U --> P[PaymentOrder]
```

An interview row stores session-level state and an optional reference to the resume and job. Questions have a position within the interview. Answers refer to questions, and individual feedback refers to answers. The interview row stores the final summary separately from individual scores. Read the model defaults and foreign key `ondelete` rules in the source. For example, interview questions have a cascading foreign key, while the interview’s job reference uses `SET NULL`. [Domain models](../backend/app/db/models/domain.py) · [User models](../backend/app/db/models/user.py)

SQLite is the default local database. PostgreSQL is configured in Docker Compose and the deployment definitions. Alembic uses the app’s metadata and each migration’s `down_revision` to work out which schema changes to apply. The checked-in chain evolves tables for AI usage, final feedback, payments, media, target role, sessions, and other fields. [Database connection](../backend/app/db/database.py) · [Migration environment](../backend/migrations/env.py) · [Migration revisions](../backend/migrations/versions)

### Payments and credits

1. `purchasePlan()` requests an order. The backend selects the amount and credit quantity from `PLANS`, creates a Razorpay order, and stores a local `PaymentOrder`.
2. The browser can submit the checkout result to `/api/payments/verify`. The API checks the provider signature and the signed-in user’s ownership of the order. Razorpay can also send a signed `payment.captured` webhook. That handler verifies the raw body before using its event fields.
3. Both paths call `_fulfill_order()`. A conditional update claims an unpaid order and grants credits and records the transaction in the same commit. Repeated delivery can retrieve the balance without granting again.
4. The backend currently spends one credit per interview started. You will see field and helper names such as `balance_minutes`, `credits_minutes`, and `grant_minutes` retained in the code. Follow their use to understand the current unit.

[Browser checkout](../js/app.js#L170) · [Payment routes](../backend/app/api/payments.py) · [Credit service](../backend/app/services/credit_service.py)

**Practice answer**

“Payment verification is idempotent. Browser verification and the webhook can both arrive for one order, so they go through the same guarded fulfillment. The paid status and credit grant share a commit.”

### Profile, analytics, and admin

- The profile API covers the account, credits, target role, practice data removal, account export, and deletion. Practice-data removal explicitly visits application records and removes related stored objects. [User routes](../backend/app/api/users.py)
- Analytics accepts events for the signed-in user and strips known sensitive top-level metadata keys. AI usage is a separate data model used for generation and scoring telemetry. [Analytics endpoint](../backend/app/api/analytics.py) · [AI usage service](../backend/app/services/usage_service.py)
- The admin HTML and JavaScript render sign-in, dashboards, users, resources, and downloads. The admin API checks the role and optionally session MFA. It aggregates the dashboard data, reads private files through storage, and writes audit events for protected access paths. [Admin UI](../admin.js) · [Admin routes](../backend/app/api/admin.py#L41) · [Admin dependency](../backend/app/api/dependencies.py#L20)

## 8. File-by-file reading order

### Browser files

| File | What to read and explain |
| --- | --- |
| [index.html](../index.html) | Application mount element, CSS links, and the JavaScript module that starts the UI. |
| [app.js](../js/app.js) | Start with the shared `state`, `render()`, and `initializeApp()`. Next read the view markup functions and `bindEvents()`. Then trace `handleFile()`, `prepareInterview()`, `submitVoiceAnswer()`, and `resultsFromApi()` in action order. Finish with the interview timer, session markers, and media cleanup. |
| [api.js](../js/api.js) | Base URL choice, `apiResponse()`, session marker, credentialed fetch, CSRF, error handling, empty 204 responses, and API groups for the features. Compare the JSON and multipart calls. |
| [runtime-config.mjs](../js/runtime-config.mjs) | An empty API origin by default. The deployment build writes the deployed API URL into the distributed module. |
| [voice.js](../js/voice.js) | The browser TTS adapter, live-transcription socket, recorded-speech provider, browser STT adapter, and getUserMedia helpers. |
| [voice-processor.js](../js/voice-processor.js) | Resamples the microphone stream and transfers 16-bit PCM buffers to the main thread. |
| [useTabTitleAnimation.mjs](../js/useTabTitleAnimation.mjs) | Tab focus and visibility handling, personalized titles, interval lifecycle, and cleanup. The two unit tests show the expected behavior. [Tab title tests](../js/useTabTitleAnimation.test.mjs) |
| [styles.css](../css/styles.css), [artwork.css](../css/artwork.css), [workspace.css](../css/workspace.css) | The admin page loads `styles.css`. The candidate page loads `workspace.css` for its layout and components and `artwork.css` for optional artwork overrides. Follow a rendered class from the markup into its stylesheet. |
| [admin.html](../admin.html), [admin.js](../admin.js) | Separate admin entry point. Trace `openAdminSession()`, `load()`, user details, downloads, refresh, and logout. |
| [favicon.svg](../favicon.svg), [artwork assets](../css/artwork), [logo assets](../logo) | Icons and brand assets used by the browser or provided as reusable exports. Review where an asset is referenced from HTML, CSS, or JavaScript. |

### Backend files

| File | What to read and explain |
| --- | --- |
| [main.py](../backend/app/main.py), [config.py](../backend/app/core/config.py) | Composition, cached environment-backed settings, CORS parsing, database URL normalization, and validation of production settings. |
| [database.py](../backend/app/db/database.py), [models/base.py](../backend/app/db/models/base.py), [models/__init__.py](../backend/app/db/models/__init__.py) | Engine, session factory, request dependency, shared Base metadata, and model registration and exports. |
| [models/user.py](../backend/app/db/models/user.py), [models/domain.py](../backend/app/db/models/domain.py) | Identity and session tables plus the feature tables. Follow ownership columns, foreign keys, unique fields, JSON, and timestamps. |
| [schemas/auth.py](../backend/app/schemas/auth.py), [schemas/domain.py](../backend/app/schemas/domain.py), [schemas/ai.py](../backend/app/schemas/ai.py) | API auth contracts, feature request and response contracts, and separate model-output contracts. |
| [api/dependencies.py](../backend/app/api/dependencies.py), [api/auth.py](../backend/app/api/auth.py) | Resolve the caller and admin privileges. Trace the endpoints for registration, login, session restore, logout, verification, recovery, and MFA. |
| [core/security.py](../backend/app/core/security.py), [core/sessions.py](../backend/app/core/sessions.py), [core/auth_rate_limit.py](../backend/app/core/auth_rate_limit.py) | Password hashing and token helpers, session lifecycle and CSRF, and shared attempt counters with a retry window. |
| [auth_email.py](../backend/app/services/auth_email.py), [auth_mfa.py](../backend/app/services/auth_mfa.py) | Email action token creation and delivery, and authenticator enrollment, encrypted secrets, code verification, and reuse protection. |
| [api/resumes.py](../backend/app/api/resumes.py), [resume_service.py](../backend/app/services/resume_service.py), [storage_service.py](../backend/app/services/storage_service.py) | Resume validation, extraction, basic and AI review, and local or S3-compatible private object operations. |
| [api/jobs.py](../backend/app/api/jobs.py), [api/users.py](../backend/app/api/users.py) | Job records and optional AI analysis, profile and credits, stored target role, data removal and export. |
| [api/interviews.py](../backend/app/api/interviews.py), [interview_questions.py](../backend/app/services/interview_questions.py) | Read `owned_interview` and answer classification first, then context assembly, create and start, prepared and live questions, answer replay and save, grading and final feedback, and finally history, completion, and deletion. The second file holds opening, ready-made and locally related questions. |
| [api/voice.py](../backend/app/api/voice.py), [voice_service.py](../backend/app/services/voice_service.py) | Audio HTTP and WebSocket routes, provider selection and validation, model loading, speech recognition, decoding, and synthesis. |
| [api/payments.py](../backend/app/api/payments.py), [credit_service.py](../backend/app/services/credit_service.py) | Server order catalog, signatures, transactional fulfillment, balance, and ledger. |
| [api/admin.py](../backend/app/api/admin.py), [api/analytics.py](../backend/app/api/analytics.py) | Admin aggregations, listings, detail, downloads and audits, and candidate event capture. |
| [llm_rate_limit.py](../backend/app/middleware/llm_rate_limit.py), [usage_service.py](../backend/app/services/usage_service.py) | The LLM guard runs as a dependency or direct call at specific sites. Usage stores tokens, latency and cost estimates and commits pending writes. |
| [interview_playbook.py](../backend/app/services/interview_playbook.py), [public_web_search.py](../backend/app/services/public_web_search.py) | Built-in playbook loading, indexing and ranking, and optional public topic validation, lookup and cached excerpts. |
| [llm_service.py](../backend/app/services/llm_service.py) | Compatibility module with older interfaces and exports. The active feature routes use the structured factory inside the `llm` package. |

The package `__init__.py` files provide package markers or imports. The visible startup command and router registrations tell you which files are entry points.

### Files inside the LLM package

| File | What it owns |
| --- | --- |
| [base.py](../backend/app/services/llm/base.py) | `LLMProvider` interface and `LLMResult` metadata. |
| [service.py](../backend/app/services/llm/service.py), [factory.py](../backend/app/services/llm/factory.py) | Provider selection and health wrapper, then structured service and optional retrieval construction. |
| [structured_service.py](../backend/app/services/llm/structured_service.py), [structured.py](../backend/app/services/llm/structured.py) | Prompt orchestration, parsing attempts, question normalization, follow-up checks, and JSON extraction and validation. |
| [interview_prompts.py](../backend/app/services/llm/interview_prompts.py) | Interviewer instructions, categories, interview format, and difficulty rules. |
| [openai_compatible_provider.py](../backend/app/services/llm/openai_compatible_provider.py) | Shared OpenAI-compatible request and response handling, provider health, and standardized errors. |
| [groq_provider.py](../backend/app/services/llm/groq_provider.py), [verda_provider.py](../backend/app/services/llm/verda_provider.py), [qwen_provider.py](../backend/app/services/llm/qwen_provider.py) | Provider-specific configuration on top of the compatible adapter. |
| [ollama_provider.py](../backend/app/services/llm/ollama_provider.py), [huggingface_provider.py](../backend/app/services/llm/huggingface_provider.py) | Their own chat request and response paths and health checks. |
| [mock_provider.py](../backend/app/services/llm/mock_provider.py), [__init__.py](../backend/app/services/llm/__init__.py) | Deterministic mock replies for practice and tests, and the module’s package marker. |

### Deployment, scripts, and tests

| Files | How to study them |
| --- | --- |
| [backend/start.sh](../backend/start.sh), [Dockerfile](../backend/Dockerfile), [docker-compose.yml](../backend/docker-compose.yml) | Understand the image build, migration-before-Uvicorn sequence, local Postgres service, and optional object storage. |
| [render.yaml](../render.yaml), [Railway infrastructure](../.railway/railway.ts), [deploy/ollama](../deploy/ollama) | Compare the repo’s hosting definitions. Railway declares an API, PostgreSQL, and a separate Ollama service. The Ollama startup script prepares configured model files. |
| [vercel.json](../vercel.json), [build-frontend.mjs](../deploy/build-frontend.mjs) | Standalone static deployment. The build copies assets, writes the API base, and adds the frontend CSP. |
| [requirements.txt](../backend/requirements.txt), [package.json](../package.json), [package-lock.json](../package-lock.json) | Runtime Python dependencies and frontend test and deployment tooling. The JavaScript app itself loads directly as browser modules. |
| [alembic.ini](../backend/alembic.ini), [migrations/env.py](../backend/migrations/env.py), [script.py.mako](../backend/migrations/script.py.mako), [versions](../backend/migrations/versions) | Alembic configuration, app metadata, the revision template, and the versioned changes. Open one add-column migration and explain how `upgrade()` and `downgrade()` differ. |
| [seed.py](../backend/scripts/seed.py), [install_voice_model.py](../backend/scripts/install_voice_model.py) | Utility entry points for seeding and installing the local Vosk model. Inspect the target settings before running a utility that writes data. |
| [conftest.py](../backend/tests/conftest.py), [session_helpers.py](../backend/tests/session_helpers.py) | Pytest setup uses temporary SQLite and uploads, a deterministic mock model, table resets, and helpers for authenticated client requests. |
| [Backend tests](../backend/tests) | Read by feature. `test_auth`, `test_interviews`, `test_resumes`, `test_jobs`, `test_payments`, `test_analytics`, `test_storage`, and `test_voice` cover APIs or services. `test_llm_provider`, `test_hosted_llm_providers`, `test_huggingface_provider`, `test_structured_llm`, `test_interview_playbook`, and `test_public_web_search` cover AI behavior and adapters. |
| [playwright.config.js](../playwright.config.js), [start-server.mjs](../e2e/start-server.mjs), [browser tests](../e2e) | Inspect fake media, temporary server setup, and the sign-in, resume review, interview, admin, and payment scenarios. The E2E session helper prepares authenticated requests. |
| [README](../README.md), [backend README](../backend/README.md), [deployment notes](../DEPLOYMENT.md), [voice test checklist](MANUAL_VOICE_TEST.md) | Use these for setup and manual testing. Resolve any differences by reading the current code path. |

Installed dependencies, generated reports, private uploads, database files, and logo exports are supporting material. Focus the code walkthrough on the project’s authored files.

## 9. Rehearse locally

From the repo root with Python dependencies installed and Node.js 20 or newer, the existing browser-test server is an easy way to explore the app with an isolated SQLite database, separate uploads, mock LLM output, and disabled email delivery.

```bash
E2E_PORT=8123 node e2e/start-server.mjs
```

Open `http://127.0.0.1:8123/` for the site and `http://127.0.0.1:8123/docs` for the API reference. Sign up with a test account, upload a synthetic PDF or DOCX, set a target role, and run a short practice session. Open browser DevTools → Network and follow these requests.

```text
POST /api/auth/register
POST /api/auth/login
POST /api/resumes/upload
PUT  /api/user/target-role
POST /api/interviews
POST /api/interviews/{id}/start
GET  /api/interviews/{id}/questions/current
POST /api/interviews/{id}/answer
POST /api/interviews/{id}/end
GET  /api/interviews/{id}
GET  /api/interviews/{id}/feedback
```

Set breakpoints in `create_interview`, `start_interview`, and `submit_answer`. For each stop, describe the values already validated, the status and ownership checks, whether a commit has happened, and which value the browser will use. Rehearse one typed interview before tracking the speech callbacks.

These tests make small, readable examples of what the application guarantees. Commands below use the repository-root `.venv` as in this checkout. If you installed dependencies into `backend/.venv`, use that interpreter instead.

```bash
(cd backend && ../.venv/bin/python -m pytest -q tests/test_interviews.py -k 'ownership_and_flow or batch_failure or credit_concurrency')
(cd backend && ../.venv/bin/python -m pytest -q tests/test_auth.py tests/test_payments.py)
node --test js/useTabTitleAnimation.test.mjs
npm run e2e
```

For real microphone and browser speech behavior, use the [manual voice checklist](MANUAL_VOICE_TEST.md). The automated browser scenarios use fake media, and the standard test environment uses the mock LLM.

## 10. Practice interview questions

**Where does execution begin?**

Uvicorn imports the FastAPI app from `main.py`. That module loads settings, registers middleware and routers, and exposes the frontend files and health endpoints. The site loads `index.html`, which imports `js/app.js`. [Backend entry point](../backend/app/main.py) · [Browser entry point](../index.html)

**What happens if someone clicks Start twice or the browser retries a submitted answer?**

Start checks existing state and uses a guarded update, committing its credit debit and opening questions together. Answer submission locks the interview, checks for a saved answer, and can return that saved turn. These mechanisms keep repeated requests from applying the same intended write again. [Interview start and answers](../backend/app/api/interviews.py)

**Why does the code release the database lock before calling the LLM for a follow-up?**

The model call is a network wait. Holding the lock during that wait delays other operations on the interview. After inference, the handler reacquires the lock and validates the turn again because the state may have changed. [Live follow-up and answer endpoint](../backend/app/api/interviews.py#L491)

**How does the server know which question is current?**

It selects the lowest question number in the interview without a corresponding answer. The answer route verifies the submitted question against that selection. [Current question lookup](../backend/app/api/interviews.py#L634)

**What happens when the AI fails at different stages?**

Resume review can keep basic suggestions. Interview question generation can use prepared or built-in questions. Final feedback can use available evaluation scores or report when scoring could not be produced. Direct analysis of a supplied nonempty job description can return an HTTP 502. [Resumes](../backend/app/api/resumes.py) · [Interviews](../backend/app/api/interviews.py) · [Jobs](../backend/app/api/jobs.py)

**How do you keep a user’s resume private?**

The file lives behind the private storage adapter. Candidate resume lookups scope the DB query by the authenticated user’s ID. Admin file reads go through role-protected API routes. [Resume routes](../backend/app/api/resumes.py) · [Storage](../backend/app/services/storage_service.py) · [Admin routes](../backend/app/api/admin.py)

**How would you scale background grading?**

The current background tasks run in the API process, and the in-memory tracking set is local to that process. One possible improvement is a durable shared job queue with an interview or answer ID for idempotency, a retry policy, and workers that reopen the database session when writing results. The database remains the source of saved answers and feedback. [Current grading implementation](../backend/app/api/interviews.py#L343)

**How do the tests distinguish between saving feedback and measuring its quality?**

The mock tests verify that the app saves responses, creates feedback in the expected shape, and advances when a provider fails. Assessing real grading quality would require representative, human-reviewed answers and comparison across runs. Browser fake-media tests validate the interaction and fallback flow. [Interview tests](../backend/tests/test_interviews.py) · [Browser interview tests](../e2e/interview.spec.js)

### Five study sessions

1. **Entry point and authentication.** Draw the request path from the login form to the cookie. In your own words, explain routers, middleware, dependencies, Pydantic, and database sessions.
2. **Resume and database.** Upload a test file. Trace the file bytes, extracted text, review status, and target role. Draw the relationships among user, resume, job, interview, question, answer, and feedback.
3. **End-to-end interview.** Step through create, start, submit, and end. Explain why the start uses one transaction and what is returned before grading finishes.
4. **Voice, model providers, and payments.** Explain a fallback from each area. Trace one payment from order creation to a single credit grant.
5. **Tests, deployment, and mock interview.** Explain one test whose result you can predict, describe how the service starts on deployment, and answer the questions above aloud without the guide.
