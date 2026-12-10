from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.api.dependencies import current_user
from app.core.auth_rate_limit import limit_attempts
from app.core.config import get_settings
from app.core.security import utcnow
from app.core.sessions import read_session, validate_origin
from app.db.database import get_db
from app.db.models.domain import AnalyticsEvent, AnalyticsVisitor
from app.db.models.user import User
from app.services.product_analytics import analytics_cookie_name, consented_visitor, emit_event, signed_visitor

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
Database = Annotated[Session, Depends(get_db)]


class ConsentRequest(BaseModel):
    enabled: bool


class AnalyticsEventCreate(BaseModel):
    event_name: Literal["interview_setup_started", "interview_opened"]
    metadata: dict | None = Field(default=None, max_length=8)


@router.get("/consent")
def consent_status(request: Request, db: Database) -> dict[str, bool]:
    return {"enabled": consented_visitor(request, db) is not None}


@router.post("/consent", dependencies=[Depends(validate_origin)])
def set_consent(payload: ConsentRequest, request: Request, response: Response, db: Database) -> dict[str, bool]:
    visitor_id = consented_visitor(request, db)
    settings = get_settings()
    if payload.enabled and visitor_id is None:
        address = request.client.host if request.client else "unknown"
        limit_attempts(db, "product-consent", 86400, (("address", address, 500),))
        visitor = AnalyticsVisitor()
        db.add(visitor)
        db.flush()
        visitor_id = visitor.id
        emit_event(db, "website_visited", request=request, visitor_id=visitor_id, user=optional_user(request, db))
        db.commit()
        response.set_cookie(
            analytics_cookie_name(), signed_visitor(visitor_id), max_age=settings.analytics_cookie_days * 86400,
            httponly=True, secure=settings.secure_auth_cookies, samesite=settings.auth_cookie_samesite, path="/",
        )
    elif not payload.enabled:
        if visitor_id is not None:
            db.execute(update(AnalyticsVisitor).where(AnalyticsVisitor.id == visitor_id).values(revoked_at=utcnow()))
            db.execute(delete(AnalyticsEvent).where(AnalyticsEvent.visitor_id == visitor_id))
            db.commit()
        response.delete_cookie(
            analytics_cookie_name(), httponly=True, secure=settings.secure_auth_cookies,
            samesite=settings.auth_cookie_samesite, path="/",
        )
    return {"enabled": payload.enabled}


def optional_user(request: Request, db: Session) -> User | None:
    try:
        return read_session(request, db).user
    except HTTPException as exc:
        if exc.status_code not in (401, 403):
            raise
        return None


@router.post("/visit", status_code=202, dependencies=[Depends(validate_origin)])
def record_visit(request: Request, db: Database) -> dict[str, str]:
    visitor_id = consented_visitor(request, db)
    if visitor_id is not None:
        limit_attempts(db, "product-visit", 3600, (("visitor", str(visitor_id), 120),))
        emit_event(db, "website_visited", request=request, visitor_id=visitor_id, user=optional_user(request, db))
        db.commit()
    return {"status": "accepted"}


@router.post("/events", status_code=202)
def record_event(
    payload: AnalyticsEventCreate, request: Request, user: Annotated[User, Depends(current_user)], db: Database,
) -> dict[str, str]:
    if consented_visitor(request, db) is not None:
        limit_attempts(db, "product-client-event", 3600, (("user", str(user.id), 120),))
        screen = (payload.metadata or {}).get("screen")
        metadata = {"screen": screen} if screen in ("interview", "setup") else {}
        emit_event(db, payload.event_name, request=request, user=user, interview_role=user.target_role, metadata=metadata)
        db.commit()
    return {"status": "accepted"}
