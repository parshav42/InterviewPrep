from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.responses import Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import admin, analytics, auth, interviews, jobs, payments, resumes, users, voice
from app.core.config import get_settings
from app.db.database import Base, engine
from app.services.auth_email import check_brevo_configuration
from app.services.llm.openai_compatible_provider import OpenAICompatibleProvider
from app.services.llm.service import get_llm_service
from app.services.voice_service import GroqTranscriptionProvider

settings = get_settings()
project_root = Path("/app") if (Path("/app") / "index.html").exists() else Path(__file__).resolve().parents[2]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.enforce_email_otp:
        check_brevo_configuration(settings)
    if settings.app_env == "development" and settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
    provider = get_llm_service().provider
    async with AsyncExitStack() as stack:
        app.state.transcription_client = await stack.enter_async_context(httpx.AsyncClient())
        if isinstance(provider, OpenAICompatibleProvider):
            await stack.enter_async_context(provider.reuse_connections())
        yield


app = FastAPI(title="InterviewAI API", version="0.1.0", lifespan=lifespan)
app.mount("/css", StaticFiles(directory=project_root / "css"), name="css")
app.mount("/js", StaticFiles(directory=project_root / "js"), name="js")
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"], expose_headers=["Retry-After"],
)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(resumes.router)
app.include_router(jobs.router)
app.include_router(interviews.router)
app.include_router(analytics.router)
app.include_router(admin.router)
app.include_router(voice.router)
app.include_router(payments.router, prefix="/api/payments", tags=["payments"])


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> Response:
    if request.url.path.startswith("/api/auth/"):
        return JSONResponse(status_code=422, content={"detail": "Check the information you entered and try again."})
    return await request_validation_exception_handler(request, error)


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; "
        "connect-src 'self' http://127.0.0.1:8002 http://localhost:8002 "
            "https://api.razorpay.com https://lumberjack.razorpay.com "
            "https://checkout.razorpay.com https://cdn.razorpay.com; "
        "media-src 'self' blob:; "
        "img-src 'self' data: blob: https://*.razorpay.com; "
        "script-src 'self' "
            "https://checkout.razorpay.com https://cdn.razorpay.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.razorpay.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
        "form-action 'self'; "
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@app.get("/health/voice", tags=["system"])
def voice_health() -> dict[str, str | None]:
    provider = GroqTranscriptionProvider(get_settings())
    return provider.health()


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(project_root / "favicon.svg", media_type="image/svg+xml")


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(project_root / "index.html")


@app.get("/index.html", include_in_schema=False)
def frontend_index() -> FileResponse:
    return FileResponse(project_root / "index.html")


@app.get("/admin.html", include_in_schema=False)
def admin_html_page() -> FileResponse:
    return FileResponse(project_root / "admin.html")


@app.get("/health/llm", tags=["system"])
async def llm_health() -> dict[str, str | bool]:
    healthy = await get_llm_service().health()
    configured = {
        "mock": True,
        "ollama": bool(settings.ollama_base_url.strip() and settings.ollama_model.strip()),
        "huggingface": bool(settings.hf_token),
        "qwen_remote": bool(settings.llm_base_url),
        "verda": bool(settings.verda_inference_api_key and settings.verda_model),
        "groq": bool(settings.groq_api_key and settings.groq_model),
    }.get(settings.llm_provider, False)
    response = {
        "status": "ok" if healthy else "unavailable",
        "configured": configured, "reachable": healthy, "provider": settings.llm_provider,
    }
    if settings.llm_provider == "verda":
        response["model"] = settings.verda_model
    elif settings.llm_provider == "groq":
        response["model"] = settings.groq_model
    return response


@app.get("/admin", include_in_schema=False)
def admin_panel() -> FileResponse:
    return FileResponse(project_root / "admin.html")


@app.get("/admin.js", include_in_schema=False)
def admin_script() -> FileResponse:
    return FileResponse(project_root / "admin.js", media_type="application/javascript")
