import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.database import SessionLocal
from app.db.models.domain import AIUsage
from app.services.llm import service as llm_service
from app.services.llm.groq_provider import GroqProvider
from app.services.llm.mock_provider import MockLLMProvider
from app.services.llm.openai_compatible_provider import LLMProviderError
from app.services.llm.verda_provider import VerdaProvider
from tests.session_helpers import auth_headers
from tests.test_resumes import pdf_bytes


@pytest.mark.parametrize(
    ("provider_type", "key_setting", "model", "endpoint", "request_options"),
    [
        pytest.param(
            VerdaProvider, "verda_inference_api_key", "deepseek-4-1-flash-1017",
            "https://inference.verda.com/v1",
            {"max_tokens": 2048, "reasoning_effort": "none"},
            id="verda",
        ),
        pytest.param(
            GroqProvider, "groq_api_key", "openai/gpt-oss-120b",
            "https://api.groq.com/openai/v1",
            {"max_completion_tokens": 4096, "reasoning_effort": "low", "include_reasoning": False},
            id="groq",
        ),
    ],
)
def test_hosted_provider_handles_interview_workflow(client, monkeypatch, provider_type, key_setting, model, endpoint, request_options):
    provider_name = provider_type.provider_name
    live_calls = []
    introduction = "I am a backend developer who enjoys improving unreliable services."
    spoken_answer = "I passed events into a queue and measured its latency before the release."
    experience_question = "You mentioned unreliable services. Could you walk me through one service you improved?"
    live_question = "You mentioned a queue. Write a function that counts how many times each event ID appears in a list."
    settings = get_settings()
    for name, value in {
        "llm_provider": provider_name,
        key_setting: SecretStr("test-inference-key"),
        "playbook_rag_enabled": False,
        "interview_web_search_enabled": False,
        "interview_followup_timeout_seconds": 0.15,
    }.items():
        monkeypatch.setattr(settings, name, value)

    async def provider_response(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-inference-key"
        if request.method == "GET":
            assert str(request.url) == f"{endpoint}/models"
            return httpx.Response(200, json={"data": [{"id": model}]})
        assert request.method == "POST"
        assert str(request.url) == f"{endpoint}/chat/completions"
        payload = json.loads(request.content)
        assert payload["model"] == model
        is_followup = "Continue the interview by asking one question aloud" in payload["messages"][0]["content"]
        for name, value in request_options.items():
            assert payload[name] == (384 if is_followup and name == "max_completion_tokens" else value)
        if provider_name == "groq":
            assert "max_tokens" not in payload
        assert payload["response_format"] == {"type": "json_object"}
        assert "response_schema" not in payload
        if is_followup:
            context = payload["messages"][1]["content"]
            assert "Role: Backend Engineer" in context
            assert "Selected difficulty: Intermediate" in payload["messages"][0]["content"]
            live_calls.append(context)
            if len(live_calls) == 1:
                assert f"Latest answer: {introduction}" in context
                assert "Next question number: 2" in context
                assert "Earlier turns:\n[none]" in context
                assert "Planned answer mode: spoken answer" in context
                question, category, detail = experience_question, "Technical", "unreliable services"
            elif len(live_calls) == 2:
                assert f"Latest question: {experience_question}" in context
                assert f"Latest answer: {spoken_answer}" in context
                assert f"A: {introduction}" in context
                assert "Planned answer mode: written code" in context
                question, category, detail = live_question, "Coding", "queue"
            elif len(live_calls) == 3:
                await asyncio.sleep(2)
                pytest.fail("The interview should fall back before Groq times out upstream")
            else:
                question, category, detail = "How did you configure Kubernetes?", "Technical", "Kubernetes"
            assert 'Resume details: {"skills":' in context and '"Python"' in context
            content = json.dumps({
                "question": question, "category": category, "difficulty": "Intermediate", "answer_detail": detail,
            })
        else:
            content = (await MockLLMProvider().generate(payload["messages"])).text
        return httpx.Response(200, json={
            "model": model,
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        })

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(provider_response))
    monkeypatch.setattr(llm_service, provider_type.__name__, lambda settings: provider_type(settings, upstream))
    llm_service.get_llm_service.cache_clear()
    try:
        assert client.get("/health/llm").json() == {
            "status": "ok", "configured": True, "reachable": True, "provider": provider_name, "model": model,
        }
        headers = auth_headers(client, f"{provider_name}-workflow@example.com")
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
        intro = client.get(f"{interview}/questions/current", headers=headers).json()
        assert intro["question_text"] == "Could you tell me a little about yourself?"
        saved = client.post(f"{interview}/answer", headers=headers, json={"question_id": intro["id"], "answer_text": introduction})
        assert saved.status_code == 200
        experience = saved.json()["next_question"]
        assert (experience["question_number"], experience["answer_mode"]) == (2, "speech")
        if provider_name == "groq":
            assert experience["question_text"] == experience_question
        else:
            assert "production reliability" in experience["question_text"]
            assert "Backend Engineer" in experience["question_text"] and not live_calls
        answer = client.post(f"{interview}/answer", headers=headers, json={
            "question_id": experience["id"],
            "answer_text": spoken_answer,
        })
        assert answer.status_code == 200
        if provider_name == "groq":
            third = answer.json()["next_question"]
            assert third["question_number"] == 3 and third["question_text"] == live_question and third["answer_mode"] == "code"
            assert client.get(f"{interview}/questions/current", headers=headers).json() == third
            replay = client.post(f"{interview}/answer", headers=headers, json={"question_id": experience["id"], "answer_text": spoken_answer})
            assert replay.json()["next_question"] == third and len(live_calls) == 2
            timed_out = client.post(f"{interview}/answer", headers=headers, json={
                "question_id": third["id"], "answer_text": "# Count each event in the queue\nreturn counts",
            })
            assert timed_out.status_code == 200 and len(live_calls) == 3
            fourth = timed_out.json()["next_question"]
            assert fourth["question_number"] == 4 and "event queues" in fourth["question_text"]
            assert client.get(f"{interview}/questions/current", headers=headers).json() == fourth

            ungrounded = client.post(f"{interview}/answer", headers=headers, json={
                "question_id": fourth["id"], "answer_text": "I measured the delay for SQL updates and compared the query plans.",
            })
            assert ungrounded.status_code == 200 and len(live_calls) == 4
            fifth = ungrounded.json()["next_question"]
            assert fifth["question_number"] == 5 and "database work" in fifth["question_text"]
            skipped = client.post(f"{interview}/answer", headers=headers, json={"question_id": fifth["id"], "skipped": True})
            assert skipped.status_code == 200 and len(live_calls) == 4
        else:
            third = answer.json()["next_question"]
            assert third["answer_mode"] == "code" and "event queues" in third["question_text"]
        assert client.post(f"{interview}/end", headers=headers).status_code == 200
        assert client.get(interview, headers=headers).json()["final_feedback_json"]["summary"]
        with SessionLocal() as db:
            usages = db.scalars(select(AIUsage)).all()
        expected_requests = {
            "resume_analysis", "job_analysis", "question_generation", "answer_evaluation", "final_feedback",
        }
        if provider_name == "groq":
            expected_requests.add("live_followup")
        assert {item.request_type for item in usages} == expected_requests
        assert {(item.provider, item.model, item.input_tokens, item.output_tokens) for item in usages} == {
            (provider_name, model, 100, 50),
        }
    finally:
        llm_service.get_llm_service.cache_clear()
        client.portal.call(upstream.aclose)


@pytest.mark.asyncio
@pytest.mark.parametrize(("provider_type", "key_setting"), [
    (VerdaProvider, "verda_inference_api_key"),
    (GroqProvider, "groq_api_key"),
])
async def test_hosted_provider_health_requires_key_and_model_access(provider_type, key_setting):
    requests = []

    def provider_response(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "different-model"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider_response)) as upstream:
        unconfigured = provider_type(Settings(**{key_setting: None}), upstream)
        assert not await unconfigured.health()
        with pytest.raises(LLMProviderError, match="API key is not configured"):
            await unconfigured.generate([])
        assert not requests

        configured = provider_type(Settings(**{key_setting: "test-inference-key"}), upstream)
        assert not await configured.health()
        assert len(requests) == 1
