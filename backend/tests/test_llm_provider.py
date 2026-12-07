import json

import httpx
import pytest

from app.core.config import Settings
from app.services.llm.ollama_provider import OllamaProvider
from app.services.llm.qwen_provider import LLMProviderError, QwenProvider
from app.services.llm.structured_service import StructuredLLMService


@pytest.mark.asyncio
async def test_ollama_uses_native_chat_with_the_interview_schema():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        payload = json.loads(request.content)
        assert payload["model"] == "qwen3:1.7b"
        assert payload["stream"] is False
        assert payload["think"] is False
        assert payload["options"]["num_ctx"] == 4096
        assert "question" in payload["format"]["required"]
        return httpx.Response(200, json={
            "model": "qwen3:1.7b",
            "message": {"content": '{"question":"How did you test the scheduler?","category":"Technical","difficulty":"Intermediate"}'},
            "prompt_eval_count": 12,
            "eval_count": 5,
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OllamaProvider(Settings(ollama_model="qwen3:1.7b", ollama_num_ctx=4096), client)
        question, usage = await StructuredLLMService(provider).generate_question("Python scheduler project")
    assert question.question == "How did you test the scheduler?"
    assert usage.provider == "ollama"
    assert (usage.input_tokens, usage.output_tokens) == (12, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize(("models", "healthy"), [([{"name": "qwen3:latest"}], True), ([{"name": "qwen3:4b"}], False)])
async def test_ollama_health_checks_the_configured_model(models, healthy):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": models})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OllamaProvider(Settings(ollama_model="qwen3"), client)
        assert await provider.health() is healthy


@pytest.mark.asyncio
async def test_qwen_provider_normalizes_openai_response():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"model": "Qwen/Qwen3-8B", "choices": [{"message": {"content": "Hello from remote Qwen"}}], "usage": {"prompt_tokens": 12, "completion_tokens": 5}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = QwenProvider(Settings(llm_base_url="https://gpu.example.com", llm_api_key="test-key"), client)
    result = await provider.generate([{"role": "user", "content": "Hello"}])
    await client.aclose()
    assert result.text == "Hello from remote Qwen"
    assert result.input_tokens == 12
    assert result.output_tokens == 5


@pytest.mark.asyncio
async def test_qwen_provider_controls_timeout_error():
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = QwenProvider(Settings(llm_base_url="https://gpu.example.com"), client)
    with pytest.raises(LLMProviderError, match="timed out"):
        await provider.generate([])
    await client.aclose()
