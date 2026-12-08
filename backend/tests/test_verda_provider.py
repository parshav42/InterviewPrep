import json

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.database import SessionLocal
from app.db.models.domain import AIUsage
from app.services.llm import service as llm_service
from app.services.llm.mock_provider import MockLLMProvider
from app.services.llm.openai_compatible_provider import LLMProviderError
from app.services.llm.verda_provider import VerdaProvider
from tests.test_interviews import auth_headers
from tests.test_resumes import pdf_bytes


MODEL = "deepseek-4-1-flash-1017"


def test_verda_handles_interview_workflow(client, monkeypatch):
    settings = get_settings()
    for name, value in {
        "llm_provider": "verda",
        "verda_inference_api_key": SecretStr("test-verda-key"),
        "playbook_rag_enabled": False,
        "interview_web_search_enabled": False,
    }.items():
        monkeypatch.setattr(settings, name, value)

    async def verda(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "inference.verda.com"
        assert request.headers["authorization"] == "Bearer test-verda-key"
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": MODEL}]})
        assert request.method == "POST"
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["model"] == MODEL
        assert payload["max_tokens"] == 2048
        assert payload["reasoning_effort"] == "none"
        assert payload["response_format"] == {"type": "json_object"}
        assert "response_schema" not in payload
        result = await MockLLMProvider().generate(payload["messages"])
        return httpx.Response(200, json={
            "model": MODEL,
            "choices": [{"message": {"content": result.text}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        })

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(verda))
    monkeypatch.setattr(llm_service, "VerdaProvider", lambda settings: VerdaProvider(settings, upstream))
    llm_service.get_llm_service.cache_clear()
    try:
        assert client.get("/health/llm").json() == {
            "status": "ok", "configured": True, "reachable": True, "provider": "verda", "model": MODEL,
        }
        headers = auth_headers(client, "verda-workflow@example.com")
        resume = client.post("/api/resumes/upload", headers=headers, files={"file": ("resume.pdf", pdf_bytes(), "application/pdf")})
        assert resume.status_code == 201
        job = client.post("/api/jobs", headers=headers, json={"title": "Backend Engineer", "job_description": "Build Python APIs"})
        assert job.status_code == 201

        draft = client.post("/api/interviews", headers=headers, json={
            "resume_id": resume.json()["id"], "job_id": job.json()["id"],
            "interview_type": "Technical", "difficulty": "Intermediate", "duration_target_minutes": 15,
        })
        assert draft.status_code == 201
        interview = f"/api/interviews/{draft.json()['id']}"
        assert client.post(f"{interview}/start", headers=headers).status_code == 200
        first = client.get(f"{interview}/questions/current", headers=headers).json()
        answer = client.post(f"{interview}/answer", headers=headers, json={
            "question_id": first["id"],
            "answer_text": "I designed a Python service and measured its latency to guide release decisions.",
        })
        assert answer.status_code == 200
        assert client.post(f"{interview}/end", headers=headers).status_code == 200
        assert client.get(interview, headers=headers).json()["final_feedback_json"]["summary"]
        with SessionLocal() as db:
            usages = db.scalars(select(AIUsage)).all()
        assert {item.request_type for item in usages} == {
            "resume_analysis", "job_analysis", "question_generation", "answer_evaluation", "final_feedback",
        }
        assert {(item.provider, item.model, item.input_tokens, item.output_tokens) for item in usages} == {
            ("verda", MODEL, 100, 50),
        }
    finally:
        llm_service.get_llm_service.cache_clear()
        client.portal.call(upstream.aclose)


@pytest.mark.asyncio
async def test_verda_health_requires_key_and_model_access():
    requests = []

    def verda(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "different-model"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(verda)) as upstream:
        unconfigured = VerdaProvider(Settings(verda_inference_api_key=None), upstream)
        assert not await unconfigured.health()
        with pytest.raises(LLMProviderError, match="API key is not configured"):
            await unconfigured.generate([])
        assert not requests

        configured = VerdaProvider(Settings(verda_inference_api_key="test-verda-key"), upstream)
        assert not await configured.health()
        assert len(requests) == 1
