from enum import StrEnum
from email.utils import parseaddr
from pathlib import Path
from functools import lru_cache
import os
from typing import Annotated, Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from email_validator import validate_email
from pydantic import BeforeValidator, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT if (BACKEND_ROOT / "index.html").is_file() else BACKEND_ROOT.parent
VOICE_MODEL_NAME = "vosk-model-small-en-us-0.15"
HINDI_VOICE_MODEL_NAME = "vosk-model-small-hi-0.22"
VOICE_DATA_ROOT = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "InterviewPrep"
DEFAULT_INTERVIEWER_NAME = "Satish Khoche"
InterviewLanguage = Literal["en", "hi"]
WhisperModel = Literal["whisper-large-v3", "whisper-large-v3-turbo"]


class InterviewerVoice(StrEnum):
    SUDHIR = "sudhir"
    OMKAR = "omkar"
    SAMMRUDHI = "sammrudhi"
    PURVA = "purva"

    @property
    def label(self) -> str:
        return self.value.capitalize()


def parse_cors_origins(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return value
    value = value.strip()
    if not value:
        return []
    if value.startswith("["):
        import json

        parsed = json.loads(value)
        if not isinstance(parsed, list) or not all(isinstance(origin, str) for origin in parsed):
            raise ValueError("CORS_ORIGINS must be a JSON array of strings")
        return [origin.strip() for origin in parsed if origin.strip()]
    return [origin.strip() for origin in value.split(",") if origin.strip()]


CorsOrigins = Annotated[list[str], NoDecode, BeforeValidator(parse_cors_origins)]


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./interviewai.db"
    jwt_secret: str = "development-only-change-me"
    auth_session_ttl_minutes: int = Field(default=60, ge=1, le=1440)
    auth_cookie_secure: bool | None = None
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_email_provider: Literal["disabled", "brevo", "resend"] = "disabled"
    auth_email_from: str = ""
    auth_public_url: str = ""
    brevo_api_key: SecretStr | None = None
    resend_api_key: SecretStr | None = None
    auth_email_delivery_tested: bool = False
    auth_require_verified_email: bool = False
    auth_require_existing_email_verification: bool = False
    auth_totp_encryption_key: SecretStr | None = None
    auth_require_admin_mfa: bool = False
    cors_origins: CorsOrigins = ["http://localhost:4173"]
    max_resume_size_bytes: int = 10 * 1024 * 1024
    tessdata_prefix: str | None = None
    storage_endpoint: str | None = None
    storage_bucket: str = "interviewai-private"
    storage_access_key: str | None = None
    storage_secret_key: str | None = None
    storage_local_root: str = ".private_uploads"
    llm_api_key: str | None = None
    llm_provider: str = "groq"
    llm_base_url: str | None = None
    llm_model: str = "Qwen/Qwen3-8B"
    llm_timeout_seconds: float = 120.0
    llm_max_tokens: int = 1000
    llm_temperature: float = 0.7
    llm_input_cost_per_1m: float = 0.0
    llm_output_cost_per_1m: float = 0.0
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_max_tokens: int = 4096
    groq_transcription_enabled: bool = True
    groq_transcription_model: WhisperModel = "whisper-large-v3"
    groq_transcription_timeout_seconds: float = Field(default=8, ge=0.1, le=10)
    voice_answer_silence_ms: int = Field(default=1850, ge=1500, le=2000)
    verda_inference_api_key: SecretStr | None = None
    verda_model: str = "deepseek-4-1-flash-1017"
    verda_max_tokens: int = 2048
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:1.7b"
    ollama_num_ctx: int = 4096
    playbook_rag_enabled: bool = True
    playbook_dir: Path = PROJECT_ROOT / "native_info"
    playbook_embed_model: str = "nomic-embed-text"
    interview_web_search_enabled: bool = True
    brave_search_api_key: SecretStr | None = None
    hf_token: str | None = None
    hf_base_url: str = "https://router.huggingface.co"
    hf_model: str = "Qwen/Qwen3-4B-Instruct-2507:fastest"
    speech_api_key: str | None = None
    vosk_model_dir: Path = VOICE_DATA_ROOT / VOICE_MODEL_NAME
    vosk_hindi_model_dir: Path = VOICE_DATA_ROOT / HINDI_VOICE_MODEL_NAME
    tts_api_key: str | None = None
    elevenlabs_api_key: SecretStr | None = None
    elevenlabs_voice_id: str = ""
    elevenlabs_voice_id_sudhir: str = ""
    elevenlabs_voice_id_omkar: str = ""
    elevenlabs_voice_id_sammrudhi: str = ""
    elevenlabs_voice_id_purva: str = ""
    elevenlabs_model_id: str = "eleven_flash_v2_5"
    elevenlabs_timeout_seconds: float = Field(default=3, ge=0.1, le=15)
    audio_retention_days: int = 7
    max_interview_questions: int = 10
    guest_free_interviews: int = Field(default=1, ge=1, le=5)
    guest_session_days: int = Field(default=7, ge=1, le=30)
    guest_signups_per_ip_per_day: int = Field(default=5, ge=1)
    guest_signups_per_day: int = Field(default=100, ge=1)
    guest_max_interview_minutes: int = Field(default=15, ge=5, le=120)
    guest_max_interview_questions: int = Field(default=6, ge=1, le=10)
    analytics_cookie_days: int = Field(default=180, ge=1, le=395)
    stt_cost_per_audio_minute: float = Field(default=0, ge=0)
    tts_cost_per_1000_characters: float = Field(default=0, ge=0)
    interview_followup_timeout_seconds: float = Field(default=1.7, ge=0.1, le=5)
    interview_feedback_timeout_seconds: float = Field(default=20, ge=0.1, le=120)
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True,
    )

    def elevenlabs_voice_id_for(self, voice: InterviewerVoice | None) -> str:
        voice_ids = {
            None: self.elevenlabs_voice_id,
            InterviewerVoice.SUDHIR: self.elevenlabs_voice_id_sudhir,
            InterviewerVoice.OMKAR: self.elevenlabs_voice_id_omkar,
            InterviewerVoice.SAMMRUDHI: self.elevenlabs_voice_id_sammrudhi,
            InterviewerVoice.PURVA: self.elevenlabs_voice_id_purva,
        }
        return voice_ids[voice].strip()

    @property
    def secure_auth_cookies(self) -> bool:
        return self.app_env == "production" if self.auth_cookie_secure is None else self.auth_cookie_secure

    @property
    def email_otp_enabled(self) -> bool:
        return self.auth_email_provider == "brevo"

    @property
    def enforce_email_otp(self) -> bool:
        return self.app_env == "production" or self.email_otp_enabled

    @property
    def auth_public_origin(self) -> str | None:
        try:
            url = urlsplit(self.auth_public_url)
            port = url.port
        except ValueError:
            return None
        schemes = {"https"} if self.app_env == "production" else {"http", "https"}
        if (
            url.hostname and url.scheme in schemes and (port is None or port > 0)
            and url.username is None and url.password is None and not url.query and not url.fragment
            and not any(char.isspace() for char in self.auth_public_url)
        ):
            return f"{url.scheme}://{url.netloc}"
        return None

    def brevo_configuration_issues(self) -> tuple[str, ...]:
        # Report only identifiers so startup and request logs never include configuration values.
        issues = []
        if not self.email_otp_enabled:
            issues.append("AUTH_EMAIL_PROVIDER")
        key = self.brevo_api_key.get_secret_value().strip() if self.brevo_api_key else ""
        if not key or not key.isascii() or not key.isprintable() or any(char.isspace() for char in key):
            issues.append("BREVO_API_KEY")
        try:
            if "\r" in self.auth_email_from or "\n" in self.auth_email_from:
                raise ValueError
            validate_email(parseaddr(self.auth_email_from)[1], check_deliverability=False)
        except ValueError:
            issues.append("AUTH_EMAIL_FROM")
        if not self.auth_public_origin:
            issues.append("AUTH_PUBLIC_URL")
        return tuple(issues)

    @model_validator(mode="after")
    @classmethod
    def require_production_secret(cls, settings: "Settings") -> "Settings":
        if settings.app_env == "production" and settings.jwt_secret == "development-only-change-me":
            raise ValueError("JWT_SECRET must be configured in production")
        if settings.app_env == "production" and "*" in settings.cors_origins:
            raise ValueError("CORS_ORIGINS must explicitly list production origins")
        if settings.app_env == "production" and not settings.secure_auth_cookies:
            raise ValueError("Production authentication cookies must be Secure")
        if settings.auth_cookie_samesite == "none" and (
            not settings.secure_auth_cookies or not settings.cors_origins or "*" in settings.cors_origins
        ):
            raise ValueError("Cross-site cookies require Secure cookies and explicit CORS origins")
        if settings.auth_email_provider == "resend" and (
            not settings.resend_api_key or not settings.resend_api_key.get_secret_value().strip()
            or not settings.auth_email_from.strip() or not settings.auth_public_origin
        ):
            raise ValueError("Configure RESEND_API_KEY, AUTH_EMAIL_FROM, and a trusted AUTH_PUBLIC_URL")
        if settings.auth_require_verified_email and (
            not settings.email_otp_enabled or not settings.auth_email_delivery_tested
        ):
            raise ValueError("Verify email delivery before requiring verified addresses")
        if settings.auth_require_existing_email_verification and not settings.auth_require_verified_email:
            raise ValueError("Enable new-account email verification before enforcing it for existing accounts")
        if settings.auth_totp_encryption_key:
            try:
                Fernet(settings.auth_totp_encryption_key.get_secret_value())
            except ValueError as error:
                raise ValueError("AUTH_TOTP_ENCRYPTION_KEY must be a valid Fernet key") from error
        if settings.auth_require_admin_mfa and not settings.auth_totp_encryption_key:
            raise ValueError("Configure AUTH_TOTP_ENCRYPTION_KEY before requiring admin MFA")
        return settings

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: str | list[str]) -> list[str]:
        return parse_cors_origins(value)

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
