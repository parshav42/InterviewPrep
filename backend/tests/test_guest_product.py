from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.config import get_settings
from app.core.sessions import session_cookie_name
from app.db.database import SessionLocal
from app.db.models.domain import AIUsage, AnalyticsEvent, Interview, ProductFeedback
from app.db.models.user import User, UserRole
from app.services import auth_email, email_verification
from tests.session_helpers import PASSWORD, auth_headers, login_account, register_account
from tests.test_resumes import pdf_bytes


def guest_headers(response):
    assert response.status_code == 201, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def make_draft(client, headers, duration=5):
    resume = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert resume.status_code == 201
    response = client.post("/api/interviews", headers=headers, json={
        "resume_id": resume.json()["id"], "interview_type": "HR", "difficulty": "Beginner",
        "duration_target_minutes": duration,
    })
    assert response.status_code == 201
    return response.json()["id"], resume.json()["id"]


def admin_headers(client):
    email = "product-admin@example.com"
    assert register_account(client, email).status_code == 201
    with SessionLocal() as db:
        user = db.query(User).filter_by(email=email).one()
        user.role = UserRole.ADMIN
        db.commit()
    return {"X-CSRF-Token": login_account(client, email).json()["csrf_token"]}


def test_guest_trial_conversion_feedback_and_admin_report(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "guest_max_interview_questions", 2)
    consent = client.post("/api/analytics/consent", json={"enabled": True})
    assert consent.status_code == 200 and "HttpOnly" in consent.headers["set-cookie"]
    response = client.post("/api/auth/guest", headers={"User-Agent": "Mobile Example"})
    headers = guest_headers(response)
    guest = response.json()["user"]
    assert guest["is_guest"] is True and guest["email"] is None
    original_cookie = response.cookies[session_cookie_name()]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert client.get("/api/auth/session").json()["user"]["id"] == guest["id"]
    assert client.post("/api/auth/guest", headers=headers).json()["user"]["id"] == guest["id"]
    assert client.get("/api/user/credits").json()["balance_interviews"] == 1
    assert client.post("/api/payments/create-order", headers=headers, json={"plan": "starter"}).status_code == 403
    assert client.get("/api/admin/product-analytics").status_code == 403
    assert client.put("/api/user/target-role", headers=headers, json={"target_role": "Backend Engineer"}).status_code == 200
    assert client.post("/api/analytics/events", headers=headers, json={"event_name": "interview_setup_started"}).status_code == 202
    first, resume_id = make_draft(client, headers)
    second, _ = make_draft(client, headers)
    start = client.post(f"/api/interviews/{first}/start", headers=headers)
    assert start.status_code == 200
    assert client.post(f"/api/interviews/{first}/start", headers=headers).status_code == 200
    assert client.post(f"/api/interviews/{second}/start", headers=headers).status_code == 402
    assert client.get("/api/user/credits").json()["balance_interviews"] == 0
    assert client.post(f"/api/interviews/{first}/end?abandon=true", headers=headers).json()["status"] == "IN_PROGRESS"

    question = start.json()["current_question"]
    voice = client.post("/api/voice/transcribe", headers=headers, data={"interview_id": first}, files={
        "audio": ("answer.wav", b"private candidate audio", "audio/wav"),
    })
    assert voice.status_code == 503
    tts = client.post("/api/voice/synthesize", headers=headers, json={"question_id": question["id"], "text": question["question_text"]})
    assert tts.status_code == 200
    first_reply = client.post(f"/api/interviews/{first}/answer", headers=headers, json={
        "question_id": question["id"], "answer_text": "Private candidate answer about leading a team through a change.",
    })
    assert first_reply.status_code == 200
    final_question = first_reply.json()["next_question"]["id"]
    final = client.post(f"/api/interviews/{first}/answer", headers=headers, json={
        "question_id": final_question, "answer_text": "I worked with colleagues to deliver a clear outcome.",
    })
    assert final.status_code == 200 and final.json()["is_complete"]
    assert client.get(f"/api/interviews/{first}").json()["final_feedback_json"]["summary"]
    feedback = {
        "satisfaction": 4, "voice_quality": 3, "interviewer_quality": 5, "problems": ["transcription"],
        "suggestions": "Private suggestion", "contact_email": "feedback@example.com",
    }
    for _ in range(2):
        assert client.post(f"/api/interviews/{first}/product-feedback", headers=headers, json=feedback).status_code == 204
    assert client.post("/api/auth/guest/convert", json={
        "email": "converted@example.com", "full_name": "Converted Candidate", "password": PASSWORD,
    }).status_code == 403
    converted = client.post("/api/auth/guest/convert", headers=headers, json={
        "email": "converted@example.com", "full_name": "Converted Candidate", "password": PASSWORD,
    })
    assert converted.status_code == 200, converted.text
    assert converted.json()["user"]["id"] == guest["id"] and not converted.json()["user"]["is_guest"]
    assert converted.cookies[session_cookie_name()] != original_cookie
    assert client.get("/api/auth/session", headers={"Cookie": f"{session_cookie_name()}={original_cookie}"}).status_code == 401
    assert client.get(f"/api/interviews/{first}").json()["status"] == "COMPLETED"
    assert client.get(f"/api/resumes/{resume_id}").status_code == 200
    assert client.get("/api/user/credits").json()["balance_interviews"] == 4
    assert login_account(client, "converted@example.com").status_code == 200

    with SessionLocal() as db:
        events = db.query(AnalyticsEvent).all()
        names = [event.event_name for event in events]
        assert names.count("interview_started") == names.count("user_feedback_submitted") == 1
        assert {"website_visited", "guest_session_created", "resume_uploaded", "interview_setup_started",
                "interview_completed", "interview_abandoned", "transcription_failed", "feedback_generated", "user_registered"} <= set(names)
        assert all(event.visitor_id for event in events)
        assert db.get(ProductFeedback, UUID(first)).contact_email == "feedback@example.com"
        assert not any("Private" in str(event.metadata_json) or "example.com" in str(event.metadata_json) for event in events)
        db.add(AIUsage(user_id=UUID(guest["id"]), provider="test", model="test", request_type="stt",
                       estimated_cost=0.123456, status="success"))
        db.commit()

    admin_headers(client)
    dashboard = client.get("/api/admin/product-analytics")
    assert dashboard.status_code == 200, dashboard.text
    report = dashboard.json()
    metrics = report["metrics"]
    assert metrics["interviews_started"] == metrics["interviews_completed"] == 1
    assert metrics["guest_conversion_rate"] == 100
    assert metrics["abandonment_rate"] == 0
    assert metrics["stt_failure_rate"] == 100 and metrics["tts_failure_rate"] == 0
    assert metrics["feedback_success_rate"] == 100
    assert metrics["average_satisfaction"] == 4
    assert report["roles"] == [{"role": "Backend engineering", "starts": 1}]
    assert report["daily_usage"][0]["estimated_cost_usd"] == 0.123456
    csv = client.get("/api/admin/product-analytics.csv")
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    assert "example.com" not in csv.text and "Private" not in csv.text and guest["id"] not in csv.text
    assert client.get("/api/admin/product-feedback").json()[0]["suggestions"] == "Private suggestion"
    assert client.get("/api/admin/product-analytics?start=2025-01-02&end=2025-01-01").status_code == 422


def test_guest_ownership_limits_and_expired_interview(client, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "auth_require_verified_email", True)
    monkeypatch.setattr(cfg, "guest_signups_per_ip_per_day", 2)
    first_headers = guest_headers(client.post("/api/auth/guest"))
    first, first_resume = make_draft(client, first_headers)
    for _ in range(2):
        assert client.post("/api/resumes/upload", headers=first_headers, files={
            "file": ("resume.pdf", pdf_bytes(), "application/pdf"),
        }).status_code == 201
    assert client.post("/api/resumes/upload", headers=first_headers, files={
        "file": ("resume.pdf", pdf_bytes(), "application/pdf"),
    }).status_code == 429
    assert client.post("/api/interviews", headers=first_headers, json={
        "resume_id": first_resume, "interview_type": "HR", "difficulty": "Beginner", "duration_target_minutes": 30,
    }).status_code == 422
    started = client.post(f"/api/interviews/{first}/start", headers=first_headers).json()
    with SessionLocal() as db:
        db.get(Interview, UUID(first)).started_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    assert client.post("/api/voice/transcribe", headers=first_headers, data={"interview_id": first}, files={
        "audio": ("answer.wav", b"audio", "audio/wav"),
    }).status_code == 403

    client.cookies.clear()
    other_headers = guest_headers(client.post("/api/auth/guest"))
    assert client.get(f"/api/resumes/{first_resume}").status_code == 404
    assert client.get(f"/api/interviews/{first}").status_code == 404
    question = started["current_question"]
    assert client.post("/api/voice/synthesize", headers=other_headers, json={
        "question_id": question["id"], "text": question["question_text"],
    }).status_code == 403
    assert client.post(f"/api/interviews/{first}/product-feedback", headers=other_headers, json={"satisfaction": 5}).status_code == 404
    client.cookies.clear()
    assert client.post("/api/auth/guest").status_code == 429


def test_guest_conversion_preserves_ownership_while_verification_is_pending(client, monkeypatch, brevo_settings):
    monkeypatch.setattr(brevo_settings, "auth_email_provider", "disabled")
    headers = guest_headers(client.post("/api/auth/guest"))
    interview_id, resume_id = make_draft(client, headers)
    assert register_account(client, "already-registered@example.com").status_code == 201
    monkeypatch.setattr(brevo_settings, "auth_email_provider", "brevo")
    monkeypatch.setattr(email_verification, "randbelow", lambda _: 42)
    delivered = []
    monkeypatch.setattr(auth_email, "send_auth_email", lambda email, subject, text, html: delivered.append((email, text)))
    duplicate = client.post("/api/auth/guest/convert", headers=headers, json={
        "email": "already-registered@example.com", "password": PASSWORD, "full_name": "Candidate",
    })
    assert duplicate.status_code == 200 and duplicate.json()["verification_required"] and not delivered
    assert client.get(f"/api/interviews/{interview_id}").status_code == 200
    email = "needs-verification@example.com"
    result = client.post("/api/auth/guest/convert", headers=headers, json={
        "email": email, "password": PASSWORD, "full_name": "Candidate",
    })
    assert result.status_code == 200 and result.json()["verification_required"]
    assert {k: v for k, v in result.json().items() if k != "email_verification_token"} == {
        k: v for k, v in duplicate.json().items() if k != "email_verification_token"
    }
    assert "Set-Cookie" not in result.headers
    assert client.get(f"/api/resumes/{resume_id}").status_code == 200
    with SessionLocal() as db:
        user = db.get(User, UUID(result.json()["user"]["id"]))
        assert user.is_guest and not user.email_verified
    assert len(delivered) == 1 and delivered[0][0] == email and "000042" in delivered[0][1]
    assert client.post("/api/auth/verify-email-code", json={
        "email": email, "code": "000042", "verification_token": result.json()["email_verification_token"],
    }).status_code == 200
    assert client.get("/api/auth/session").json()["user"]["email_verified"]
    assert not client.get("/api/auth/session").json()["user"]["is_guest"]
    assert client.get(f"/api/interviews/{interview_id}").status_code == 200
    assert client.get(f"/api/resumes/{resume_id}").status_code == 200


def test_report_counts_expired_interviews_and_feedback_failure(client, monkeypatch):
    from app.services.llm.structured_service import StructuredLLMService

    monkeypatch.setattr(get_settings(), "guest_free_interviews", 2)

    async def fail_feedback(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(StructuredLLMService, "generate_final_feedback", fail_feedback)
    assert client.post("/api/analytics/consent", json={"enabled": True}).status_code == 200
    headers = guest_headers(client.post("/api/auth/guest"))
    first, _ = make_draft(client, headers)
    second, _ = make_draft(client, headers)
    started = client.post(f"/api/interviews/{first}/start", headers=headers)
    assert started.status_code == 200
    assert client.post(f"/api/interviews/{first}/answer", headers=headers, json={
        "question_id": started.json()["current_question"]["id"],
        "answer_text": "I compared two approaches and explained the tradeoffs to my team.",
    }).status_code == 200
    assert client.post(f"/api/interviews/{first}/end", headers=headers).status_code == 200
    assert client.get(f"/api/interviews/{first}").json()["final_feedback_json"]
    assert client.post(f"/api/interviews/{second}/start", headers=headers).status_code == 200
    with SessionLocal() as db:
        failure = db.query(AnalyticsEvent).filter_by(event_name="feedback_failed").one()
        assert failure.error_category == "timeout"
        db.get(Interview, UUID(second)).started_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    admin_headers(client)
    report = client.get("/api/admin/product-analytics").json()["metrics"]
    assert report["guest_accounts"] == 1
    assert report["interviews_abandoned"] == 1 and report["abandonment_rate"] == 50
    assert report["feedback_success_rate"] == 0
    old = client.get("/api/admin/product-analytics?start=2025-01-01&end=2025-01-02").json()["metrics"]
    assert old["interviews_started"] == 0 and old["feedback_success_rate"] is None
