from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import UUID

import fitz
from docx import Document

from app.db.database import SessionLocal
from app.db.models.domain import Resume
from app.schemas.ai import CandidateProfile, QuestionOutput
from app.services.llm.base import LLMResult
from app.services.llm.qwen_provider import LLMProviderError
from app.services.llm.structured_service import StructuredLLMService
from app.services.storage_service import PrivateStorage


from tests.session_helpers import auth_headers


def pdf_bytes():
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Candidate Python FastAPI experience")
    content = document.tobytes()
    document.close()
    return content


def test_resume_upload_list_get_delete_and_isolation(client):
    owner = auth_headers(client, "resume-owner@example.com")
    other = auth_headers(client, "resume-other@example.com")
    response = client.post("/api/resumes/upload", headers=owner, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert response.status_code == 201
    resume_id = response.json()["id"]
    assert client.get("/api/resumes", headers=owner).json()[0]["id"] == resume_id
    assert client.get(f"/api/resumes/{resume_id}", headers=owner).status_code == 200
    assert client.get(f"/api/resumes/{resume_id}", headers=other).status_code == 404
    with SessionLocal() as db:
        key = db.get(Resume, UUID(resume_id)).storage_key
    assert PrivateStorage().exists(key)
    assert client.delete(f"/api/resumes/{resume_id}", headers=owner).status_code == 204
    assert not PrivateStorage().exists(key)
    assert client.get(f"/api/resumes/{resume_id}", headers=owner).status_code == 404


def test_resume_rejects_invalid_and_oversized_files(client):
    headers = auth_headers(client, "resume-validation@example.com")
    invalid = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", b"not a pdf", "application/pdf")})
    assert invalid.status_code == 422
    oversized = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", b"x" * (10 * 1024 * 1024 + 1), "application/pdf")})
    assert oversized.status_code == 413


def test_upload_returns_extracted_text(client):
    headers = auth_headers(client, "resume-preview@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert response.status_code == 201
    payload = response.json()
    assert payload["extracted_text_preview"]
    assert "Candidate Python FastAPI experience" in payload["extracted_text_preview"]
    assert payload["extracted_text"] == "Candidate Python FastAPI experience"
    assert payload["parsed"]["skills"]
    assert payload["parsed"]["summary"]


def test_upload_extracts_docx_table_text_in_document_order(client):
    document = Document()
    document.add_paragraph("Candidate experience")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Platform engineering with PostgreSQL"
    document.add_paragraph("Training and education")
    source = BytesIO()
    document.save(source)
    headers = auth_headers(client, "table-resume@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={
        "file": ("resume.docx", source.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    })
    assert response.status_code == 201
    assert response.json()["extracted_text"].splitlines() == [
        "Candidate experience", "Platform engineering with PostgreSQL", "Training and education",
    ]


def test_upload_runs_and_saves_friendly_resume_review(client):
    headers = auth_headers(client, "resume-review@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert response.status_code == 201
    resume = response.json()
    assert resume["parsed_profile_json"]["resume_review_status"] == "processing"

    detail = client.get(f"/api/resumes/{resume['id']}", headers=headers).json()
    assert detail["parsed_profile_json"]["resume_review_status"] == "complete"
    assert detail["parsed_profile_json"]["resume_improvements"]
    assert all(isinstance(item, str) and item for item in detail["parsed_profile_json"]["resume_improvements"])


def test_resume_review_falls_back_when_provider_is_unavailable(client, monkeypatch):
    async def provider_unavailable(self, text):
        raise LLMProviderError("The provider is temporarily unavailable")

    monkeypatch.setattr(StructuredLLMService, "analyze_resume", provider_unavailable)
    headers = auth_headers(client, "resume-review-down@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert response.status_code == 201
    assert response.json()["parsed_profile_json"]["resume_improvements"]

    detail = client.get(f"/api/resumes/{response.json()['id']}", headers=headers).json()
    assert detail["parsed_profile_json"]["resume_review_status"] == "basic"
    assert len(detail["parsed_profile_json"]["resume_improvements"]) == 3


def test_stalled_review_can_retry_using_the_saved_text(client, monkeypatch):
    headers = auth_headers(client, "saved-resume-review@example.com")
    other = auth_headers(client, "other-review-user@example.com")
    upload = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert upload.status_code == 201
    resume = upload.json()
    path = f"/api/resumes/{resume['id']}"
    with SessionLocal() as db:
        saved = db.get(Resume, UUID(resume["id"]))
        saved.parsed_profile_json = {"resume_review_status": "processing", "resume_improvements": []}
        saved.updated_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    legacy = client.get("/api/resumes", headers=headers).json()[0]
    assert legacy["parsed_profile_json"]["resume_review_status"] == "basic"
    assert legacy["parsed_profile_json"]["resume_improvements"]
    assert client.post(f"{path}/review", headers=other).status_code == 404
    calls = []

    async def analyze_resume(self, text):
        calls.append(text)
        return CandidateProfile(resume_improvements=["Describe how you used FastAPI in your project."]), LLMResult(text="{}")

    monkeypatch.setattr(StructuredLLMService, "analyze_resume", analyze_resume)
    retry = client.post(f"{path}/review", headers=headers)
    assert retry.status_code == 202
    assert retry.json()["parsed_profile_json"]["resume_review_status"] == "processing"
    assert retry.json()["parsed_profile_json"]["resume_improvements"]
    reviewed = client.get(path, headers=headers).json()
    assert reviewed["parsed_profile_json"]["resume_review_status"] == "complete"
    assert reviewed["parsed_profile_json"]["resume_improvements"] == ["Describe how you used FastAPI in your project."]
    assert calls == [resume["extracted_text"]]


def test_upload_invalid_returns_error(client):
    headers = auth_headers(client, "resume-invalid@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.txt", b"hello world", "text/plain")})
    assert response.status_code == 415
    assert "Only PDF and DOCX resumes" in response.json()["detail"]


def test_upload_blank_pdf_returns_error(client):
    headers = auth_headers(client, "resume-scanned@example.com")
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), " ")
    payload = document.tobytes()
    document.close()
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", payload, "application/pdf")})
    assert response.status_code == 422
    assert "Could not extract text from this PDF" in response.json()["detail"]


def test_resume_prepares_followup_from_full_text(client, monkeypatch):
    question = "How did you prevent double bookings in your calendar scheduler?"
    analyzed_text = []

    async def analyze_resume(self, text):
        analyzed_text.append(text)
        return CandidateProfile(interview_questions=[question]), LLMResult(text="{}")

    async def generate_batch(self, context, *, difficulty, **kwargs):
        assert question in context
        return [QuestionOutput(question=question, category="Technical", difficulty=difficulty)], LLMResult(text="{}")

    monkeypatch.setattr(StructuredLLMService, "analyze_resume", analyze_resume)
    monkeypatch.setattr(StructuredLLMService, "generate_question_batch", generate_batch)
    headers = auth_headers(client, "prepared-followup@example.com")
    with fitz.open() as document:
        page = document.new_page()
        for line in range(20):
            page.insert_text((72, 72 + line * 22), f"Project {line}: Developed a reliable Python API for customers.")
        document.new_page().insert_text((72, 72), "Final project: Built a calendar scheduler.")
        content = document.tobytes()

    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", content, "application/pdf")})
    assert response.status_code == 201
    resume = response.json()
    assert resume["extracted_text"].endswith("Final project: Built a calendar scheduler.")
    assert analyzed_text == [resume["extracted_text"]]
    detail = client.get(f"/api/resumes/{resume['id']}", headers=headers).json()
    assert detail["extracted_text"] == resume["extracted_text"]
    assert "interview_questions" not in detail["parsed_profile_json"]
    assert "extracted_text" not in client.get("/api/resumes", headers=headers).json()[0]

    request = {"resume_id": resume["id"], "interview_type": "Mixed", "difficulty": "Intermediate", "duration_target_minutes": 30}
    interview_id = client.post("/api/interviews", headers=headers, json=request).json()["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        starts = [pool.submit(client.post, f"/api/interviews/{interview_id}/start", headers=headers) for _ in range(2)]
        assert [start.result().status_code for start in starts] == [200, 200]
    path = f"/api/interviews/{interview_id}"
    current = client.get(f"{path}/questions/current", headers=headers).json()
    for number in (1, 2):
        assert current["question_number"] == number
        answer = client.post(f"{path}/answer", headers=headers, json={"question_id": current["id"], "skipped": True})
        assert answer.status_code == 200
        current = answer.json()["next_question"]
    assert current["question_number"] == 3 and current["question_text"] == question


def test_resume_is_still_available_if_llm_fails(client, monkeypatch):
    async def provider_unavailable(self, text, **kwargs):
        raise LLMProviderError("The provider is temporarily unavailable")

    monkeypatch.setattr(StructuredLLMService, "analyze_resume", provider_unavailable)
    monkeypatch.setattr(StructuredLLMService, "generate_question_batch", provider_unavailable)
    headers = auth_headers(client, "resume-provider-down@example.com")
    response = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
    assert response.status_code == 201
    resume = response.json()
    detail = client.get(f"/api/resumes/{resume['id']}", headers=headers).json()
    assert detail["extracted_text"] == resume["extracted_text"]
    assert "python" in detail["parsed_profile_json"]["skills"]
    request = {"resume_id": resume["id"], "interview_type": "Mixed", "difficulty": "Intermediate", "duration_target_minutes": 30}
    interview_id = client.post("/api/interviews", headers=headers, json=request).json()["id"]
    assert client.post(f"/api/interviews/{interview_id}/start", headers=headers).status_code == 200
    path = f"/api/interviews/{interview_id}"
    current = client.get(f"{path}/questions/current", headers=headers).json()
    assert current["question_text"] == "Could you tell me a little about yourself?"
    for _ in range(2):
        answer = client.post(f"{path}/answer", headers=headers, json={"question_id": current["id"], "skipped": True})
        assert answer.status_code == 200
        current = answer.json()["next_question"]
    assert current["question_number"] == 3
    assert current["question_text"] == "Describe a time you had to learn something quickly to finish an assignment."
