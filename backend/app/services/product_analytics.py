import hmac
import re
from datetime import timedelta
from uuid import UUID

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import keyed_digest, utcnow
from app.db.models.domain import AnalyticsEvent, AnalyticsVisitor, Interview
from app.db.models.user import User


ROLE_GROUPS = (
    ("Backend engineering", r"backend|back.end|server.side"),
    ("Frontend engineering", r"frontend|front.end|ui engineer"),
    ("Full-stack engineering", r"full.stack"),
    ("Software engineering", r"software|developer|programmer"),
    ("Data and AI", r"data|machine learning|\bai\b|analytics"),
    ("Cloud and infrastructure", r"cloud|devops|security|infrastructure|\bsre\b"),
    ("Product and design", r"product|designer|\bux\b"),
    ("Finance and operations", r"finance|accountant|operations|business analyst"),
    ("Sales and support", r"sales|support|customer|marketing"),
    ("People and HR", r"human resources|recruit|\bhr\b"),
)
ERROR_CATEGORIES = {
    "timeout", "network", "rate_limited", "provider_unavailable", "invalid_response", "invalid_audio",
    "empty_audio", "unsupported_audio", "audio_too_large", "NoSpeechDetected", "InvalidVoiceAudio",
    "not_configured", "upstream_http_error", "TimeoutExpired", "CalledProcessError", "OSError", "fallback",
}


def analytics_cookie_name() -> str:
    return "__Host-interviewai_analytics" if get_settings().secure_auth_cookies else "interviewai_analytics"


def signed_visitor(visitor_id: UUID) -> str:
    identifier = str(visitor_id)
    return f"{identifier}.{keyed_digest('analytics-visitor', identifier)}"


def consented_visitor(request: Request, db: Session) -> UUID | None:
    identifier, _, signature = request.cookies.get(analytics_cookie_name(), "").partition(".")
    try:
        visitor_id = UUID(identifier)
    except ValueError:
        return None
    if not hmac.compare_digest(signature.encode(), keyed_digest("analytics-visitor", identifier).encode()):
        return None
    return active_visitor(db, visitor_id)


def active_visitor(db: Session, visitor_id: UUID | None) -> UUID | None:
    if visitor_id is None:
        return None
    return db.scalar(select(AnalyticsVisitor.id).where(
        AnalyticsVisitor.id == visitor_id, AnalyticsVisitor.revoked_at.is_(None),
        AnalyticsVisitor.consented_at > utcnow() - timedelta(days=get_settings().analytics_cookie_days),
    ))


def device_category(request: Request) -> str:
    agent = request.headers.get("user-agent", "").casefold()
    if "tablet" in agent or "ipad" in agent or ("android" in agent and "mobile" not in agent):
        return "tablet"
    if "mobile" in agent or "iphone" in agent:
        return "mobile"
    return "desktop" if agent else "unknown"


def role_category(role: str | None) -> str | None:
    if not role:
        return None
    return next((name for name, pattern in ROLE_GROUPS if re.search(pattern, role.casefold())), "Other")


def emit_event(
    db: Session, name: str, *,
    request: Request | None = None, user: User | None = None, visitor_id: UUID | None = None,
    interview: Interview | None = None, interview_role: str | None = None,
    duration_seconds: int | None = None, error: str | None = None, metadata: dict | None = None,
) -> None:
    if visitor_id is None:
        if request is not None:
            visitor_id = consented_visitor(request, db)
        elif interview is not None:
            visitor_id = active_visitor(db, interview.analytics_visitor_id)
    if visitor_id is None:
        return
    # Serialize writes against withdrawal so a background task cannot recreate withdrawn events.
    if not db.scalar(update(AnalyticsVisitor).where(
        AnalyticsVisitor.id == visitor_id, AnalyticsVisitor.revoked_at.is_(None),
        AnalyticsVisitor.consented_at > utcnow() - timedelta(days=get_settings().analytics_cookie_days),
    ).values(revoked_at=AnalyticsVisitor.revoked_at).returning(AnalyticsVisitor.id)):
        return
    actor = interview.analytics_actor if interview else None
    db.add(AnalyticsEvent(
        event_name=name, visitor_id=visitor_id, user_id=user.id if user else interview.user_id if interview else None,
        interview_id=interview.id if interview else None,
        actor_kind=actor or ("guest" if user and user.is_guest else "registered" if user else "anonymous"),
        device_category=device_category(request) if request is not None else interview.analytics_device if interview else None,
        role_category=role_category(interview_role) if interview_role else interview.analytics_role if interview else None,
        duration_seconds=duration_seconds if duration_seconds is not None else interview.actual_duration_seconds if interview else None,
        error_category=error if error in ERROR_CATEGORIES else "other" if error else None,
        metadata_json=metadata or {},
    ))
