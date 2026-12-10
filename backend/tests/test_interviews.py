import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from threading import Event
from uuid import UUID
from zipfile import ZipFile

import pytest
from fastapi import HTTPException

from app.db.database import SessionLocal
from app.db.models.domain import AIUsage, Answer, Credit, CreditTransaction, Interview, InterviewMedia, InterviewQuestion, InterviewStatus, Resume
from app.schemas.ai import QuestionOutput
from app.services.llm.base import LLMResult
from app.services.llm.structured_service import StructuredLLMService
from app.services.storage_service import PrivateStorage
from tests.test_resumes import pdf_bytes


from tests.session_helpers import auth_headers, session_headers


def test_interview_ownership_and_flow(client):
    owner = auth_headers(client, "owner@example.com")
    other = auth_headers(client, "other@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    job = client.post("/api/jobs", headers=owner, json={"title": "ML Engineer", "job_description": "Build models"}).json()
    assert client.get(f"/api/jobs/{job['id']}", headers=other).status_code == 404
    interview = client.post("/api/interviews", headers=owner, json={"job_id": job["id"], "resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    assert client.get(f"/api/interviews/{interview['id']}", headers=other).status_code == 404
    started = client.post(f"/api/interviews/{interview['id']}/start", headers=owner)
    assert started.status_code == 200
    assert datetime.fromisoformat(started.json()["expires_at"]).tzinfo is not None
    questions = client.get(f"/api/interviews/{interview['id']}/questions/current", headers=owner)
    assert questions.status_code == 200
    assert started.json()["current_question"] == questions.json()
    question_text = questions.json()["question_text"]
    assert client.post(f"/api/interviews/{interview['id']}/answer", headers=owner, json={"question_id": questions.json()["id"], "answer_text": question_text}).status_code == 422
    feedback = client.post(f"/api/interviews/{interview['id']}/answer", headers=owner, json={"question_id": questions.json()["id"], "answer_text": "I would explain the design and measure the outcome."})
    assert feedback.status_code == 200
    assert feedback.json()["feedback_pending"] is True
    assert client.get(f"/api/interviews/{interview['id']}/feedback", headers=owner).json()[0]["technical_score"] > 0
    resumed = client.get(f"/api/interviews/{interview['id']}", headers=owner)
    assert resumed.status_code == 200
    assert resumed.json()["current_question"] == feedback.json()["next_question"]


def test_end_interview_succeeds_first_time(client):
    owner = auth_headers(client, "end-success@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    assert client.post(f"/api/interviews/{interview['id']}/start", headers=owner).status_code == 200

    response = client.post(f"/api/interviews/{interview['id']}/end", headers=owner)
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "COMPLETED"
    assert payload["ended_at"]
    assert payload["actual_duration_seconds"] is not None


def test_end_interview_twice_returns_200(client):
    owner = auth_headers(client, "end-twice@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    assert client.post(f"/api/interviews/{interview['id']}/start", headers=owner).status_code == 200

    first = client.post(f"/api/interviews/{interview['id']}/end", headers=owner)
    assert first.status_code == 200
    second = client.post(f"/api/interviews/{interview['id']}/end", headers=owner)
    assert second.status_code == 200
    assert second.json()["status"] == "COMPLETED"


def test_end_interview_unknown_id_returns_404(client):
    owner = auth_headers(client, "end-missing@example.com")
    unknown_id = UUID("11111111-1111-4111-8111-111111111111")
    response = client.post(f"/api/interviews/{unknown_id}/end", headers=owner)
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_end_interview_null_started_at_no_crash(client):
    owner = auth_headers(client, "end-null-started@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    with SessionLocal() as db:
        row = db.get(Interview, UUID(interview["id"]))
        row.status = InterviewStatus.IN_PROGRESS
        row.started_at = None
        db.commit()

    response = client.post(f"/api/interviews/{interview['id']}/end", headers=owner)
    assert response.status_code == 200
    assert response.json()["actual_duration_seconds"] is None


def test_end_interview_other_user_returns_404(client):
    owner = auth_headers(client, "end-owner@example.com")
    other = auth_headers(client, "end-other@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()

    response = client.post(f"/api/interviews/{interview['id']}/end", headers=other)
    assert response.status_code == 404


def test_admin_routes_require_role(client):
    user = auth_headers(client, "user@example.com")
    assert client.get("/api/admin/dashboard", headers=user).status_code == 403


def test_admin_user_detail_includes_profile_resume_and_media(client):
    from uuid import UUID

    from app.core.security import hash_password
    from app.db.database import SessionLocal
    from app.db.models.domain import InterviewMedia
    from app.db.models.user import User, UserRole

    with SessionLocal() as db:
        admin_user = User(email="admin@example.com", password_hash=hash_password("correct horse battery"), full_name="Site Admin", role=UserRole.ADMIN, email_verified=True)
        db.add(admin_user)
        db.commit()

    owner = auth_headers(client, "detail-user@example.com")
    valid_pdf = pdf_bytes()
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("履歴書.pdf", valid_pdf, "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
    interview_id = UUID(interview["id"])
    with SessionLocal() as db:
        db.add(InterviewMedia(user_id=user_id, interview_id=interview_id, media_type="photo", storage_key="uploads/demo/capture.jpg", original_filename="capture.jpg", file_size=1024, content_type="image/jpeg", metadata_json={"camera": "front", "resolution": "1280x720"}))
        db.commit()

    admin_login = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "correct horse battery"})
    assert admin_login.status_code == 200, admin_login.text
    admin_headers = session_headers(admin_login)
    response = client.get(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["resume"]["filename"] == "履歴書.pdf"
    assert len(payload["interviews"]) >= 1
    assert len(payload["media"]) == 1
    assert payload["media"][0]["metadata"]["camera"] == "front"
    downloaded = client.get(payload["resume"]["download_url"], headers=admin_headers)
    assert downloaded.status_code == 200 and downloaded.content == valid_pdf
    assert "filename*=UTF-8''" in downloaded.headers["content-disposition"]


def test_admin_user_download_all_bundle_includes_resume_and_media(client):
    from uuid import UUID

    from app.core.security import hash_password
    from app.db.database import SessionLocal
    from app.db.models.domain import InterviewMedia
    from app.db.models.user import User, UserRole

    with SessionLocal() as db:
        db.add(User(email="admin@example.com", password_hash=hash_password("correct horse battery"), full_name="Site Admin", role=UserRole.ADMIN, email_verified=True))
        db.commit()

    owner = auth_headers(client, "bundle-user@example.com")
    valid_pdf = pdf_bytes()
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", valid_pdf, "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
    interview_id = UUID(interview["id"])
    PrivateStorage().put("uploads/demo/capture.jpg", b"fake-jpg-data")
    with SessionLocal() as db:
        db.add(InterviewMedia(user_id=user_id, interview_id=interview_id, media_type="photo", storage_key="uploads/demo/capture.jpg", original_filename="capture.jpg", file_size=1024, content_type="image/jpeg", metadata_json={"camera": "front", "resolution": "1280x720"}))
        db.commit()

    admin_login = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "correct horse battery"})
    assert admin_login.status_code == 200, admin_login.text
    headers = session_headers(admin_login)

    response = client.get(f"/api/admin/users/{user_id}/download-all", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    with ZipFile(BytesIO(response.content)) as bundle:
        assert bundle.read("resume/resume.pdf") == valid_pdf
        assert bundle.read("media/capture.jpg") == b"fake-jpg-data"


def test_question_cap_completes_interview_and_persists_final_feedback(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "max_interview_questions", 3)
    owner = auth_headers(client, "cap@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    interview_id = interview["id"]
    assert client.post(f"/api/interviews/{interview_id}/start", headers=owner).status_code == 200

    for answer_number in range(3):
        question = client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).json()
        response = client.post(f"/api/interviews/{interview_id}/answer", headers=owner, json={"question_id": question["id"], "answer_text": f"A detailed answer {answer_number + 1} with evidence"})
        assert response.status_code == 200

    completed = client.get(f"/api/interviews/{interview_id}", headers=owner).json()
    assert completed["status"] == "COMPLETED"
    assert completed["final_feedback_json"]["summary"]
    assert client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).status_code == 204
    assert len(client.get(f"/api/interviews/{interview_id}/feedback", headers=owner).json()) == 3


@pytest.mark.parametrize("has_evaluation", [False, True])
def test_feedback_timeout_preserves_saved_answers(client, monkeypatch, has_evaluation):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "max_interview_questions", 2)
    monkeypatch.setattr(settings, "interview_feedback_timeout_seconds", 0.1)
    original = StructuredLLMService.evaluate_answer

    async def evaluate(self, question, answer, context, **kwargs):
        if has_evaluation and answer == "I designed an API and measured its performance.":
            return await original(self, question, answer, context, **kwargs)
        await asyncio.sleep(10)
        pytest.fail("A stalled evaluation should be cancelled")

    monkeypatch.setattr(StructuredLLMService, "evaluate_answer", evaluate)
    owner = auth_headers(client, "feedback-timeout@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={
        "resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 15,
    }).json()
    path = f"/api/interviews/{interview['id']}"
    question = client.post(f"{path}/start", headers=owner).json()["current_question"]
    for text in ("I designed an API and measured its performance.", "I compared alternatives and tested them under load."):
        saved = client.post(f"{path}/answer", headers=owner, json={"question_id": question["id"], "answer_text": text})
        assert saved.status_code == 200
        question = saved.json()["next_question"]
    final = client.get(path, headers=owner).json()
    assert final["status"] == "COMPLETED"
    if has_evaluation:
        assert final["overall_score"] > 0
        assert "1 of your 2 submitted answers" in final["final_feedback_json"]["summary"]
        assert final["final_feedback_json"]["strengths"]
    else:
        assert final["overall_score"] is None
        assert "Your answers were saved" in final["final_feedback_json"]["summary"]
    with SessionLocal() as db:
        assert db.query(Answer).count() == 2


def test_interview_asks_multiple_questions(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_interview_questions", 3)
    owner = auth_headers(client, "multiple-questions@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post(f"/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    interview_id = interview["id"]
    assert client.post(f"/api/interviews/{interview_id}/start", headers=owner).status_code == 200

    question_numbers = []
    question_texts = set()
    for answer_number in range(3):
        question = client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).json()
        question_numbers.append(question["question_number"])
        if answer_number == 0:
            assert question["question_text"] == "Could you tell me a little about yourself?"
        elif answer_number == 1:
            assert "Building on what you just shared" in question["question_text"]
        if answer_number < 2:
            assert question["answer_mode"] == "speech"
        assert question["question_text"] not in question_texts
        question_texts.add(question["question_text"])
        response = client.post(f"/api/interviews/{interview_id}/answer", headers=owner, json={"question_id": question["id"], "answer_text": f"A detailed answer with evidence {answer_number + 1}"})
        assert response.status_code == 200
        payload = response.json()
        if answer_number < 2:
            assert payload["next_question"]["question_number"] == answer_number + 2
            assert payload["is_complete"] is False
        else:
            assert payload["next_question"] is None
            assert payload["is_complete"] is True

    assert question_numbers == [1, 2, 3]


def test_batch_failure_uses_ready_questions(client, monkeypatch):
    from app.services.llm.qwen_provider import LLMProviderError

    async def fail_batch(self, context, **kwargs):
        raise LLMProviderError("provider unavailable", error_type="provider_unavailable")

    monkeypatch.setattr(StructuredLLMService, "generate_question_batch", fail_batch)
    owner = auth_headers(client, "fallback@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    interview_id = interview["id"]
    assert client.post(f"/api/interviews/{interview_id}/start", headers=owner).status_code == 200
    for number in range(1, 3):
        question = client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).json()
        assert question["question_number"] == number
        response = client.post(f"/api/interviews/{interview_id}/answer", headers=owner, json={"question_id": question["id"], "skipped": True})
        assert response.status_code == 200
    assert response.json()["next_question"]["question_number"] == 3
    assert response.json()["next_question"]["question_text"] == "How do you investigate a problem when the cause is unclear?"


def test_questions_advance_while_ollama_prepares_and_grades(client, monkeypatch):
    planning_started = Event()
    release_plan = Event()
    grading_started = Event()
    release_grade = Event()
    original_evaluate = StructuredLLMService.evaluate_answer
    personalized = "How would you diagnose an intermittent database deadlock?"

    async def plan(self, context, *, interview_type, difficulty, count):
        assert "Q2" in context and "Q3" not in context and "Role: Backend Engineer" in context
        assert (interview_type, difficulty, count) == ("Technical", "Advanced", 8)
        planning_started.set()
        assert await asyncio.to_thread(release_plan.wait, 10)
        return [QuestionOutput(question=personalized, category="Technical", difficulty=difficulty)], LLMResult(text="{}")

    async def evaluate(self, question, answer, context, **kwargs):
        grading_started.set()
        assert await asyncio.to_thread(release_grade.wait, 10)
        return await original_evaluate(self, question, answer, context, **kwargs)

    monkeypatch.setattr(StructuredLLMService, "generate_question_batch", plan)
    monkeypatch.setattr(StructuredLLMService, "evaluate_answer", evaluate)
    owner = auth_headers(client, "interview-while-preparing@example.com")
    assert client.put("/api/user/target-role", headers=owner, json={"target_role": "Backend Engineer"}).status_code == 200
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Advanced", "duration_target_minutes": 30}).json()
    path = f"/api/interviews/{interview['id']}"

    def current():
        return client.get(f"{path}/questions/current", headers=owner).json()

    def answer(question, **fields):
        return client.post(f"{path}/answer", headers=owner, json={"question_id": question["id"], **fields})

    with ThreadPoolExecutor(max_workers=2) as executor:
        start = executor.submit(client.post, f"{path}/start", headers=owner)
        try:
            assert planning_started.wait(5)
            first = current()
            assert first["question_number"] == 1
            first_answer = executor.submit(answer, first, answer_text="I checked query plans and measured database latency.")
            assert grading_started.wait(5)
            # A replay while grading is in progress returns the same saved answer and the next question.
            replay = answer(first, answer_text="I checked query plans and measured database latency.")
            assert replay.json()["feedback_pending"] is True
            second = replay.json()["next_question"]
            assert second["question_number"] == 2
            next_question = answer(second, skipped=True).json()["next_question"]
            assert next_question["question_number"] == 3

            release_plan.set()
            assert start.result(timeout=5).status_code == 200
            assert current() == next_question
            following = answer(next_question, skipped=True).json()["next_question"]
            assert (following["question_number"], following["question_text"]) == (4, personalized)
            release_grade.set()
            assert first_answer.result(timeout=5).json()["answer_id"] == replay.json()["answer_id"]
        finally:
            release_plan.set()
            release_grade.set()

    with SessionLocal() as db:
        assert db.query(Answer).filter(Answer.question_id == UUID(first["id"])).count() == 1
        assert db.query(InterviewQuestion).filter(InterviewQuestion.interview_id == UUID(interview["id"]), InterviewQuestion.question_number == 3).count() == 1


def test_ending_early_cancels_unneeded_question_preparation(client, monkeypatch):
    drafting = Event()
    cancelled = Event()

    async def plan(self, context, **kwargs):
        drafting.set()
        try:
            await asyncio.wait_for(asyncio.Event().wait(), timeout=10)
        finally:
            cancelled.set()

    monkeypatch.setattr(StructuredLLMService, "generate_question_batch", plan)
    owner = auth_headers(client, "end-while-drafting@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={
        "resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 15,
    }).json()
    path = f"/api/interviews/{interview['id']}"
    with ThreadPoolExecutor(max_workers=1) as executor:
        start = executor.submit(client.post, f"{path}/start", headers=owner)
        assert drafting.wait(5)
        ended = client.post(f"{path}/end", headers=owner)
        assert ended.status_code == 200 and ended.json()["status"] == "COMPLETED"
        assert cancelled.wait(3)
        assert start.result(timeout=3).status_code == 200
    assert client.get(path, headers=owner).json()["final_feedback_json"]


def test_start_interview_without_credits_returns_no_credits_payload(client):
    owner = auth_headers(client, "no-credits@example.com")
    user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()

    with SessionLocal() as db:
        credit = db.query(Credit).filter(Credit.user_id == user_id).one()
        credit.balance_minutes = 0
        db.commit()

    response = client.post(f"/api/interviews/{interview['id']}/start", headers=owner)
    assert response.status_code == 402
    payload = response.json()
    assert payload["detail"] == "no_credits"
    assert payload["message"] == "You've used all your interviews. Buy more to continue."


def test_credit_concurrency_allows_only_one_debit(client):
    owner = auth_headers(client, "credits@example.com")
    user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
    with SessionLocal() as db:
        db.query(Credit).filter(Credit.user_id == user_id).update({"balance_minutes": 30})
        db.commit()

    def debit():
        with SessionLocal() as db:
            try:
                from app.services.credit_service import debit_minutes
                debit_minutes(db, user_id, 30, "parallel-test")
                db.commit()
                return "success"
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: debit(), range(2)))
    assert sorted(outcomes, key=str) == [402, "success"]
    with SessionLocal() as db:
        credit = db.query(Credit).filter(Credit.user_id == user_id).one()
        debits = db.query(CreditTransaction).filter(CreditTransaction.user_id == user_id, CreditTransaction.transaction_type == "DEBIT").all()
        assert credit.balance_minutes == 0
        assert len(debits) == 1


def test_llm_rate_limit_allows_under_rejects_over_and_resets(client, monkeypatch):
    import app.middleware.llm_rate_limit as limiter

    monkeypatch.setattr(limiter, "MAX_REQUESTS_PER_MINUTE", 2)
    owner = auth_headers(client, "rate@example.com")
    user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
    from app.middleware.llm_rate_limit import check_llm_rate_limit
    from app.db.models.user import User

    with SessionLocal() as db:
        user = db.get(User, user_id)
        check_llm_rate_limit(user, db)
        db.add_all([AIUsage(user_id=user_id, provider="test", model="test", request_type="test", created_at=datetime.now(timezone.utc)) for _ in range(2)])
        db.commit()
        with pytest.raises(HTTPException) as error:
            check_llm_rate_limit(user, db)
        assert error.value.status_code == 429
        assert error.value.headers["Retry-After"] == "60"
        db.query(AIUsage).update({"created_at": datetime.now(timezone.utc) - timedelta(minutes=2)})
        db.commit()
        check_llm_rate_limit(user, db)


def test_answer_quality_signal_classification():
    from app.api.interviews import classify_answer, classify_answer_quality

    assert classify_answer("I don't know") == "give_up"
    assert classify_answer("next question") == "skip"
    assert classify_answer("Can we move on to the next question?") == "skip"
    assert classify_answer("I pass requests to workers and test each failure mode.") == "normal"
    assert classify_answer("I don't know why it failed, so I checked the logs.") == "normal"
    assert classify_answer("मुझे नहीं पता।") == "give_up"
    assert classify_answer("अगला सवाल।") == "skip"
    assert classify_answer("") == "empty"
    assert classify_answer_quality("I don't know") == "vague"
    assert classify_answer_quality("I would explain the design and share the measurable outcome.") == "strong"
    assert classify_answer_quality("sorry this feels bad") == "emotional"
    assert classify_answer_quality("three words only") == "short"
    assert classify_answer_quality("I am not sure") == "vague"


def test_weak_answers_and_skip_commands_move_forward(client):
    owner = auth_headers(client, "weak-answers@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    interview_id = interview["id"]
    assert client.post(f"/api/interviews/{interview_id}/start", headers=owner).status_code == 200
    current = client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).json()

    give_up = client.post(f"/api/interviews/{interview_id}/answer", headers=owner, json={"question_id": current["id"], "answer_text": "I don't know"})
    assert give_up.status_code == 200, give_up.text
    assert give_up.json()["next_question"]["question_text"] != current["question_text"]

    next_question = client.get(f"/api/interviews/{interview_id}/questions/current", headers=owner).json()
    skip = client.post(f"/api/interviews/{interview_id}/answer", headers=owner, json={"question_id": next_question["id"], "answer_text": "next question"})
    assert skip.status_code == 200, skip.text
    assert skip.json()["next_question"] is not None


def test_remove_user_data_deletes_resources(client):
    owner = auth_headers(client, "cleanup@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    job = client.post("/api/jobs", headers=owner, json={"title": "ML Engineer", "job_description": "Build models"}).json()
    interview = client.post("/api/interviews", headers=owner, json={"job_id": job["id"], "resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    question = client.post(f"/api/interviews/{interview['id']}/start", headers=owner)
    assert question.status_code == 200
    current = client.get(f"/api/interviews/{interview['id']}/questions/current", headers=owner).json()
    client.post(f"/api/interviews/{interview['id']}/answer", headers=owner, json={"question_id": current["id"], "answer_text": "I built a recommendation system and improved accuracy by 12 percent."})

    media_key = "uploads/practice-removal/sample.jpg"
    storage = PrivateStorage()
    storage.put(media_key, b"sample")
    with SessionLocal() as db:
        user_id = UUID(client.get("/api/user/profile", headers=owner).json()["id"])
        from app.db.models.domain import AnalyticsEvent
        db.add(AnalyticsEvent(user_id=user_id, event_name="interview_started", interview_id=UUID(interview["id"]), metadata_json={"source": "test"}))
        db.add(InterviewMedia(user_id=user_id, interview_id=UUID(interview["id"]), media_type="photo", storage_key=media_key))
        resume_key = db.get(Resume, UUID(resume["id"])).storage_key
        db.commit()
    assert storage.exists(resume_key) and storage.exists(media_key)

    response = client.delete("/api/user/data", headers=owner)
    assert response.status_code == 200
    payload = response.json()
    assert payload["removed"]["resumes"] >= 1
    assert payload["removed"]["jobs"] >= 1
    assert payload["removed"]["interviews"] >= 1
    assert client.get("/api/user/profile", headers=owner).status_code == 200
    assert client.get("/api/interviews", headers=owner).json() == []
    assert not storage.exists(resume_key) and not storage.exists(media_key)
    with SessionLocal() as db:
        assert db.query(InterviewMedia).filter_by(user_id=user_id).count() == 0
        assert db.query(AIUsage).filter_by(user_id=user_id).count() == 0


def test_history_returns_real_score_and_duration(client):
    owner = auth_headers(client, "history@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    with SessionLocal() as db:
        from app.db.models.domain import Interview
        row = db.get(Interview, UUID(interview["id"]))
        row.started_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        row.ended_at = datetime.now(timezone.utc)
        row.actual_duration_seconds = 300
        row.overall_score = 86.5
        row.status = "COMPLETED"
        db.commit()

    history = client.get("/api/interviews", headers=owner).json()
    assert len(history) == 1
    assert history[0]["duration_seconds"] == 300
    assert history[0]["score"] == 86.5
    assert "status" not in history[0]


def test_interview_prompt_includes_last_answer_quality(client, monkeypatch):
    owner = auth_headers(client, "prompt@example.com")
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    interview = client.post("/api/interviews", headers=owner, json={"resume_id": resume["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 30}).json()
    start = client.post(f"/api/interviews/{interview['id']}/start", headers=owner)
    assert start.status_code == 200
    first_question = client.get(f"/api/interviews/{interview['id']}/questions/current", headers=owner).json()

    original = StructuredLLMService.evaluate_answer
    captured = {}

    async def capture(self, question, answer, context, **settings):
        captured["context"] = context
        return await original(self, question, answer, context, **settings)

    monkeypatch.setattr(StructuredLLMService, "evaluate_answer", capture)
    response = client.post(f"/api/interviews/{interview['id']}/answer", headers=owner, json={"question_id": first_question["id"], "answer_text": "I don't know"})
    assert response.status_code == 200
    assert "Last answer quality: vague" in captured["context"]


def test_saved_role_is_used_for_new_interviews_and_codes_are_graded(client):
    owner = auth_headers(client, "target-role@example.com")
    assert client.put("/api/user/target-role", headers=owner, json={"target_role": "  "}).status_code == 422
    saved = client.put("/api/user/target-role", headers=owner, json={"target_role": "  Data Analyst  "})
    assert saved.json()["target_role"] == "Data Analyst"
    assert client.get("/api/user/profile", headers=owner).json()["target_role"] == "Data Analyst"
    resume = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")}).json()
    options = {"resume_id": resume["id"], "difficulty": "Advanced", "duration_target_minutes": 15}
    first = client.post("/api/interviews", headers=owner, json={**options, "interview_type": "HR Interview"}).json()
    assert client.put("/api/user/target-role", headers=owner, json={"target_role": "Backend Engineer"}).status_code == 200
    second = client.post("/api/interviews", headers=owner, json={**options, "interview_type": "Technical Interview"}).json()
    assert client.get(f"/api/jobs/{first['job_id']}", headers=owner).json()["title"] == "Data Analyst"
    assert client.get(f"/api/jobs/{second['job_id']}", headers=owner).json()["title"] == "Backend Engineer"

    first_path = f"/api/interviews/{first['id']}"
    assert client.post(f"{first_path}/start", headers=owner).status_code == 200
    intro = client.get(f"{first_path}/questions/current", headers=owner).json()
    advance = client.post(f"{first_path}/answer", headers=owner, json={"question_id": intro["id"], "skipped": True})
    assert advance.status_code == 200
    hr = advance.json()["next_question"]
    assert hr["question_number"] == 2
    assert (hr["category"], hr["answer_mode"], hr["difficulty"]) == ("HR", "speech", "Advanced")
    assert "Data Analyst" in hr["question_text"]

    second_path = f"/api/interviews/{second['id']}"
    assert client.post(f"{second_path}/start", headers=owner).status_code == 200
    opening = client.get(f"{second_path}/questions/current", headers=owner).json()
    assert opening["answer_mode"] == "speech"
    response = client.post(f"{second_path}/answer", headers=owner, json={
        "question_id": opening["id"], "answer_text": "I wrote integration tests for a scheduling project to verify database transactions.",
    })
    assert response.status_code == 200
    experience = response.json()["next_question"]
    assert experience["question_number"] == 2
    assert experience["question_text"] == "You mentioned database work. What was one decision you personally made in that work?"
    response = client.post(f"{second_path}/answer", headers=owner, json={"question_id": experience["id"], "skipped": True})
    assert response.status_code == 200
    coding = response.json()["next_question"]
    assert coding["question_number"] == 3
    assert (coding["category"], coding["answer_mode"], coding["difficulty"]) == ("Coding", "code", "Advanced")
    assert client.get(f"{second_path}/questions/current", headers=owner).json()["answer_mode"] == "code"
    result = client.post(f"{second_path}/answer", headers=owner, json={"question_id": coding["id"], "answer_text": "pass"})
    assert result.status_code == 200
    assert len(client.get(f"{second_path}/feedback", headers=owner).json()) == 2
