import csv
from datetime import date, datetime, timedelta, timezone
from io import StringIO

from sqlalchemy import case, distinct, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.config import get_settings
from app.db.models.domain import AIUsage, AnalyticsEvent, Interview, InterviewStatus, ProductFeedback
from app.db.models.user import User


def utc_midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)


def ratio(part: int, total: int) -> float | None:
    return round(part * 100 / total, 2) if total else None


def product_report(db: Session, start_day: date, end_day: date) -> dict:
    start, end = utc_midnight(start_day), utc_midnight(end_day + timedelta(days=1))
    now = min(end, datetime.now(timezone.utc))
    event = AnalyticsEvent
    in_range = (event.visitor_id.is_not(None), event.event_timestamp >= start, event.event_timestamp < end)

    def count(statement):
        return db.scalar(statement) or 0

    def rounded(value):
        return round(value, 2) if value is not None else None

    counts = dict(db.execute(select(event.event_name, func.count()).where(*in_range).group_by(event.event_name)).all())
    def events(name):
        return counts.get(name, 0)

    active = {
        label: count(select(func.count(distinct(event.user_id))).where(
            event.visitor_id.is_not(None), event.event_timestamp >= end - timedelta(days=days),
            event.event_timestamp < end,
        ))
        for label, days in (("daily_active_users", 1), ("weekly_active_users", 7), ("monthly_active_users", 30))
    }

    if db.get_bind().dialect.name == "sqlite":
        elapsed_seconds = (func.julianday(now) - func.julianday(Interview.started_at)) * 86400
    else:
        elapsed_seconds = func.extract("epoch", now - Interview.started_at)
    departure = aliased(AnalyticsEvent)
    left = select(departure.id).where(
        departure.interview_id == event.interview_id, departure.event_name == "interview_abandoned",
        departure.visitor_id.is_not(None), departure.event_timestamp < end,
    ).exists()
    # Use the start cohort and evaluate its lifecycle at the end of the selected period.
    abandoned = count(select(func.count(distinct(event.interview_id))).join(Interview, Interview.id == event.interview_id).where(
        *in_range, event.event_name == "interview_started",
        or_(Interview.ended_at.is_(None), Interview.ended_at >= end, Interview.status != InterviewStatus.COMPLETED),
        or_(left, elapsed_seconds >= Interview.duration_target_minutes * 60),
    ))

    registered = aliased(AnalyticsEvent)
    converted = select(registered.id).where(
        registered.user_id == event.user_id, registered.event_name == "user_registered",
        registered.visitor_id.is_not(None), registered.event_timestamp >= event.event_timestamp,
        registered.event_timestamp < end,
    ).exists()
    guest_cohort = (event.event_name == "guest_session_created", event.user_id.is_not(None))
    guests_observed = count(select(func.count(distinct(event.user_id))).where(*in_range, *guest_cohort))
    converted_guests = count(select(func.count(distinct(event.user_id))).where(*in_range, *guest_cohort, converted))

    rating_range = (ProductFeedback.created_at >= start, ProductFeedback.created_at < end)
    ratings = db.execute(select(
        func.count(), func.avg(ProductFeedback.satisfaction), func.avg(ProductFeedback.voice_quality),
        func.avg(ProductFeedback.interviewer_quality),
    ).where(*rating_range)).one()
    distribution = dict(db.execute(select(ProductFeedback.satisfaction, func.count()).where(
        *rating_range,
    ).group_by(ProductFeedback.satisfaction)).all())
    roles = db.execute(
        select(event.role_category, func.count().label("starts")).where(
            *in_range, event.event_name == "interview_started", event.role_category.is_not(None),
        ).group_by(event.role_category).order_by(func.count().desc(), event.role_category)
    )
    usage_day = func.date(AIUsage.created_at)
    usage = db.execute(
        select(usage_day, func.count(), func.sum(case((AIUsage.status != "success", 1), else_=0)),
               func.sum(AIUsage.estimated_cost)).where(
            AIUsage.created_at >= start, AIUsage.created_at < end,
        ).group_by(usage_day).order_by(usage_day)
    )
    settings = get_settings()
    return {
        "start": start_day.isoformat(), "end": end_day.isoformat(),
        "metrics": {
            "total_visits": events("website_visited"),
            "unique_visitors": count(select(func.count(distinct(event.visitor_id))).where(*in_range, event.event_name == "website_visited")),
            **active,
            "guest_accounts": count(select(func.count()).select_from(User).where(
                User.guest_created_at < end, or_(User.registered_at.is_(None), User.registered_at >= end),
            )),
            "registered_accounts": count(select(func.count()).select_from(User).where(
                User.is_guest.is_(False), func.coalesce(User.registered_at, User.created_at) < end,
            )),
            "new_registrations": count(select(func.count()).select_from(User).where(
                User.is_guest.is_(False), func.coalesce(User.registered_at, User.created_at) >= start,
                func.coalesce(User.registered_at, User.created_at) < end,
            )),
            "guest_sessions_created": events("guest_session_created"),
            "interviews_started": events("interview_started"),
            "interviews_completed": events("interview_completed"),
            "interviews_abandoned": abandoned,
            "abandonment_rate": ratio(abandoned, events("interview_started")),
            "average_interview_seconds": rounded(db.scalar(select(func.avg(event.duration_seconds)).where(
                *in_range, event.event_name == "interview_completed",
            ))),
            "stt_failure_rate": ratio(events("transcription_failed"), events("transcription_failed") + events("transcription_succeeded")),
            "tts_failure_rate": ratio(events("tts_failed"), events("tts_failed") + events("tts_succeeded")),
            "feedback_success_rate": ratio(events("feedback_generated"), events("feedback_generated") + events("feedback_failed")),
            "guest_conversion_rate": ratio(converted_guests, guests_observed),
            "converted_guests": converted_guests,
            "satisfaction_responses": ratings[0],
            "average_satisfaction": rounded(ratings[1]),
            "average_voice_quality": rounded(ratings[2]),
            "average_interviewer_quality": rounded(ratings[3]),
        },
        "satisfaction_distribution": {str(value): distribution.get(value, 0) for value in range(1, 6)},
        "roles": [{"role": role, "starts": total} for role, total in roles],
        "daily_usage": [
            {"date": str(day), "requests": total, "failures": failed, "estimated_cost_usd": round(cost, 6)}
            for day, total, failed, cost in usage
        ],
        "cost_rates_configured": any((
            settings.llm_input_cost_per_1m, settings.llm_output_cost_per_1m,
            settings.stt_cost_per_audio_minute, settings.tts_cost_per_1000_characters,
        )),
    }


def report_csv(report: dict) -> str:
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["section", "date", "metric", "value"])
    writer.writerow(["metadata", report["end"], "cost_rates_configured", report["cost_rates_configured"]])
    writer.writerows(("summary", report["end"], metric, value) for metric, value in report["metrics"].items())
    writer.writerows(("role", report["end"], row["role"], row["starts"]) for row in report["roles"])
    writer.writerows(("rating", report["end"], f"satisfaction_{rating}", count)
                     for rating, count in report["satisfaction_distribution"].items())
    for row in report["daily_usage"]:
        writer.writerows(("daily_usage", row["date"], metric, row[metric])
                         for metric in ("requests", "failures", "estimated_cost_usd"))
    return output.getvalue()
