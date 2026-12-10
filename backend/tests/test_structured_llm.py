import json

import pytest

from app.schemas.ai import FinalFeedback
from app.services.llm.base import LLMResult
from app.services.llm.interview_prompts import question_category
from app.services.llm.structured_service import StructuredLLMService
from app.services.llm.structured import parse_structured


class FakeProvider:
    def __init__(self):
        self.calls = 0

    async def generate(self, messages, **kwargs):
        _ = (messages, kwargs)
        self.calls += 1
        if self.calls == 1:
            return LLMResult(text="not json", model="test", provider="test")
        return LLMResult(text='{"question":"Explain your deployment choice.","category":"Technical","difficulty":"Intermediate","rationale":"Uses the target role context."}', model="test", provider="test")

    async def health(self):
        return True


class ResumePromptProvider:
    def __init__(self):
        self.messages = []

    async def generate(self, messages, **kwargs):
        _ = kwargs
        self.messages = messages
        return LLMResult(
            text='{"resume_improvements":["If accurate, add a measurable result."]}',
            model="test",
            provider="test",
        )

    async def health(self):
        return True


@pytest.mark.asyncio
async def test_structured_service_retries_once_and_validates():
    provider = FakeProvider()
    result, metadata = await StructuredLLMService(provider).generate_question("role: ML Engineer")
    assert result.question.startswith("Explain")
    assert provider.calls == 2
    assert metadata.model == "test"


@pytest.mark.asyncio
@pytest.mark.parametrize(("format_name", "category", "level", "guidance"), [
    ("Technical Interview", "Coding", "Intermediate", "implementation decision"),
    ("HR Interview", "HR", "Beginner", "simple examples"),
    ("Behavioral Interview", "Behavioral", "Advanced", "meaningful trade-off"),
    ("Mixed Interview", "Technical", "Intermediate", "Rotate between technical"),
])
async def test_interview_prompt_uses_selected_format_and_level(format_name, category, level, guidance):
    class CaptureProvider(FakeProvider):
        async def generate(self, messages, **kwargs):
            assert format_name.removesuffix(" Interview") + " interview." in messages[0]["content"]
            assert f"Selected difficulty: {level}." in messages[0]["content"]
            assert guidance in messages[0]["content"]
            assert "Role: Backend Engineer" in messages[1]["content"]
            return LLMResult(text=json.dumps({"question": "Could you give a specific example?", "category": category, "difficulty": "Intermediate"}))

    question, _ = await StructuredLLMService(CaptureProvider()).generate_question(
        "Role: Backend Engineer", interview_type=format_name, difficulty=level,
    )
    assert question.category == category
    assert question.difficulty == level


@pytest.mark.asyncio
async def test_hindi_followup_checks_the_exact_answer_detail():
    class HindiProvider(FakeProvider):
        async def generate(self, messages, **kwargs):
            return LLMResult(text=json.dumps({
                "question": "जाल की मरम्मत करते समय आपने कौन-सी सावधानी बरती?",
                "category": "Technical",
                "difficulty": "Intermediate",
                "answer_detail": "जाल",
            }, ensure_ascii=False))

    service = StructuredLLMService(HindiProvider())
    question, _ = await service.generate_live_followup(
        "Interview language: Hindi", answer="मैंने जाल की मरम्मत की।", interview_type="Technical", difficulty="Intermediate",
    )
    assert question.question.startswith("जाल")
    with pytest.raises(ValueError, match="detail from the latest answer"):
        await service.generate_live_followup(
            "Interview language: Hindi", answer="मैंने जेल की मरम्मत की।", interview_type="Technical", difficulty="Intermediate",
        )


@pytest.mark.asyncio
async def test_resume_analysis_prompt_requests_friendly_grounded_improvements():
    provider = ResumePromptProvider()
    profile, _ = await StructuredLLMService(provider).analyze_resume("Built a Python API.")

    assert profile.resume_improvements == ["If accurate, add a measurable result."]
    prompt = provider.messages[0]["content"]
    assert "3-5 concise, encouraging, practical suggestions" in prompt
    assert "Never invent experience, skills, metrics, or credentials" in prompt


def test_parse_structured_accepts_json_surrounded_by_model_text():
    result = parse_structured('Thinking... ```json\n{"overall_score": 82, "summary": "Strong answer."}\n```', FinalFeedback)
    assert result.overall_score == 82
    assert result.summary == "Strong answer."


@pytest.mark.parametrize(("question", "model_category", "expected"), [
    ("Write a function called find_overlapping_appointments that takes a list of appointments.", "Technical", "Coding"),
    ("Thanks for that. Could you write a SQL query that counts overlapping bookings?", "Technical", "Coding"),
    ("Explain how you would write a function to find overlapping appointments.", "Coding", "Technical"),
    ("How would you write a function to find overlapping appointments?", "Coding", "Technical"),
])
def test_question_category_distinguishes_writing_code_from_explaining_code(question, model_category, expected):
    assert question_category(question, model_category) == expected


def test_final_feedback_normalizes_single_recommendation():
    result = parse_structured('{"overall_score": 82, "summary": "Strong answer.", "recommended_practice": "Practice model monitoring."}', FinalFeedback)
    assert result.recommended_practice == ["Practice model monitoring."]


@pytest.mark.asyncio
async def test_final_feedback_prompt_makes_improvement_items_actionable():
    class CaptureProvider(FakeProvider):
        async def generate(self, messages, **kwargs):
            self.messages = messages
            return LLMResult(
                text='{"overall_score":82,"summary":"Strong answer.","weaknesses":["Quantify the outcome."],"recommended_practice":["Practice model monitoring."]}',
                model="test",
                provider="test",
            )

    provider = CaptureProvider()
    await StructuredLLMService(provider).generate_final_feedback("Backend role", "Answer evaluation notes")

    prompt = provider.messages[0]["content"]
    assert "one short, plain-language action" in prompt
    assert "Start each item with an action verb" in prompt
    assert "do not write a problem description without a clear next step" in prompt
