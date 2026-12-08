import json

import httpx
import pytest

from app.services.llm.base import LLMResult
from app.services.llm.structured_service import StructuredLLMService
from app.services.public_web_search import PublicWebSearch, public_search_topic


CONTEXT = "Candidate name: Morgan Lee\nRole: Backend Engineer\nResume: Private candidate resume text."
FALLBACK_QUESTION = "Could you explain an approach you used to keep data consistent?"
RESEARCH_QUESTION = "How would you use an exclusion constraint to prevent overlapping bookings in PostgreSQL?"


def question_result(question):
    return LLMResult(text=json.dumps({"question": question, "category": "Technical", "difficulty": "Intermediate"}),
                     input_tokens=12, output_tokens=5)


def draft_result(topic, *, source="public_web"):
    result = question_result(FALLBACK_QUESTION)
    result.text = json.dumps({"source": source, "public_search_topic": topic, "fallback": json.loads(result.text)})
    return result


class ScriptedProvider:
    def __init__(self, *results):
        self.results = iter(results)
        self.messages = []

    async def generate(self, messages, **kwargs):
        self.messages.append(messages)
        return next(self.results)


@pytest.mark.asyncio
async def test_requested_web_lookup_uses_public_topic_and_rewrites_question():
    searches = []

    def handler(request):
        searches.append(request)
        assert request.url.params.get("q") == "PostgreSQL exclusion constraints"
        assert "Morgan" not in str(request.url) and "resume" not in str(request.url)
        if request.url.host == "en.wikipedia.org":
            return httpx.Response(200, json={"pages": [
                {"id": 12, "title": "Database index", "excerpt": "An <span>exclusion constraint</span> checks specified operators across rows."},
            ]})
        return httpx.Response(200, json={"items": [
            {"question_id": 34, "title": "Prevent overlapping bookings", "excerpt": "Use a range overlap operator."},
        ]})

    provider = ScriptedProvider(
        draft_result("PostgreSQL exclusion constraints"),
        question_result(RESEARCH_QUESTION),
    )
    search = PublicWebSearch(transport=httpx.MockTransport(handler))
    service = StructuredLLMService(provider, web_search=search)
    result, usage = await service.generate_question(CONTEXT, interview_type="Technical", difficulty="Advanced")
    assert result.question == RESEARCH_QUESTION and result.difficulty == "Advanced"
    assert usage.input_tokens == 24 and usage.output_tokens == 10
    reference_prompt = provider.messages[1][1]["content"]
    assert "https://en.wikipedia.org/?curid=12" in reference_prompt
    assert "https://stackoverflow.com/q/34" in reference_prompt
    assert "<span>" not in reference_prompt
    await search.search_public_web("PostgreSQL exclusion constraints")
    assert len(searches) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("topic", "source"), [
    ("Python lists", "local"), (None, "public_web"), ("Morgan Lee internal project", "public_web"),
    ("morgan@example.com", "public_web"), ("https://example.com", "public_web"),
])
async def test_absent_or_private_topics_stay_local(topic, source):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    provider = ScriptedProvider(draft_result(topic, source=source))
    service = StructuredLLMService(provider, web_search=PublicWebSearch(transport=httpx.MockTransport(handler)))
    result, _ = await service.generate_question(CONTEXT)
    assert result.question == FALLBACK_QUESTION
    assert not calls


@pytest.mark.asyncio
async def test_failed_search_keeps_the_original_question():
    provider = ScriptedProvider(draft_result("PostgreSQL exclusion constraints"))
    search = PublicWebSearch(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    result, _ = await StructuredLLMService(provider, web_search=search).generate_question(CONTEXT)
    assert result.question == FALLBACK_QUESTION
    assert len(provider.messages) == 1


@pytest.mark.asyncio
async def test_brave_adds_broader_references_and_keeps_its_key_on_the_brave_request():
    def handler(request):
        if request.url.host == "api.search.brave.com":
            assert request.headers["X-Subscription-Token"] == "test-token"
            assert request.url.path == "/res/v1/llm/context"
            return httpx.Response(200, json={"grounding": {"generic": [
                {"title": "Exclusion Constraints", "url": "https://www.postgresql.org/docs/current/ddl-constraints.html",
                 "snippets": ["An exclusion constraint compares rows using operators."]},
            ]}})
        assert "X-Subscription-Token" not in request.headers
        return httpx.Response(503)

    search = PublicWebSearch(brave_key="test-token", transport=httpx.MockTransport(handler))
    references = await search.search_public_web("PostgreSQL exclusion constraints")
    assert len(references) == 1
    assert references[0].title == "Exclusion Constraints"
    assert references[0].excerpt == "An exclusion constraint compares rows using operators."


def test_public_topic_supports_common_technical_names():
    assert public_search_topic("ASP.NET dependency injection", CONTEXT) == "ASP.NET dependency injection"
    assert public_search_topic("C++ move semantics", CONTEXT) == "C++ move semantics"
    assert public_search_topic("HTTP caching", CONTEXT) == "HTTP caching"
