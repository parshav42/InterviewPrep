from pathlib import Path

import fitz
import pytest

from app.core.config import Settings
from app.services.interview_playbook import InterviewPlaybook, PlaybookPassage
from app.services.llm.mock_provider import MockLLMProvider
from app.services.llm.structured_service import StructuredLLMService


def write_playbook(path: Path, opening_text: str) -> None:
    with fitz.open() as document:
        for heading, text in (("Interview opening", opening_text), ("Scoring", "Use behavioral anchors to score evidence.")):
            page = document.new_page()
            page.insert_text((72, 72), heading)
            page.insert_text((72, 105), text)
        path.write_bytes(document.tobytes())


def test_playbook_reuses_json_and_refreshes_a_changed_pdf(tmp_path, monkeypatch):
    source = tmp_path / "guide.pdf"
    write_playbook(source, "Welcome the candidate and explain the format.")
    settings = Settings(playbook_dir=tmp_path)
    playbook = InterviewPlaybook(settings)
    batches = []

    def embed(texts):
        batches.append(texts)
        return [[0.0, 1.0] if "score" in text.casefold() else [1.0, 0.0] for text in texts]

    monkeypatch.setattr(playbook, "_embed", embed)
    index, built = playbook.ensure_index()
    assert built
    assert [p.page for p in index.passages] == [1, 2]
    assert batches[0][0].startswith("search_document: ")
    assert batches[0][2].startswith("search_query: ")
    original_cache = playbook.path.read_bytes()

    reopened = InterviewPlaybook(settings)
    monkeypatch.setattr(reopened, "_embed", embed)
    assert reopened.ensure_index()[1] is False
    assert reopened.search_interview_playbook("scoring", limit=1)[0].page == 2
    assert len(batches) == 1
    assert playbook.path.read_bytes() == original_cache
    assert reopened.search_interview_playbook("How to score evidence?", limit=1)[0].page == 2
    assert batches[-1] == ["search_query: How to score evidence?"]

    write_playbook(source, "Introduce the exercise and let the candidate ask for clarification.")
    assert reopened.ensure_index()[1] is True
    assert "introduce the exercise" in reopened.search_interview_playbook("opening", limit=1)[0].text.casefold()
    assert len(batches) == 3


@pytest.mark.asyncio
async def test_interview_retrieves_playbook_topics_for_each_phase(tmp_path, monkeypatch):
    class CapturingProvider(MockLLMProvider):
        def __init__(self):
            self.requests = []

        async def generate(self, messages, **kwargs):
            self.requests.append(messages)
            return await super().generate(messages, **kwargs)

    playbook = InterviewPlaybook(Settings(playbook_dir=tmp_path))
    requests = []

    def guidance(topics):
        requests.append(topics)
        return [PlaybookPassage(source="guide.pdf", page=9, heading="Follow-ups", text="Probe for specific evidence.")]

    monkeypatch.setattr(playbook, "guidance", guidance)
    provider = CapturingProvider()
    service = StructuredLLMService(provider, playbook=playbook)
    await service.generate_question("Current question number: 1", interview_type="HR Interview")
    await service.generate_question("Current question number: 2", interview_type="HR Interview", question_number=2)
    await service.evaluate_answer("Write a function.", "return 1", "Technical role", is_code=True)
    await service.generate_final_feedback("Technical role", "Evidence from the candidate's answers")
    assert requests == [("opening", "hr"), ("followup", "hr"), ("scoring", "coding"), ("feedback", "scoring")]
    assert all("guide.pdf, page 9" in messages[1]["content"] for messages in provider.requests)
    assert all("actual candidate evidence" in messages[0]["content"] for messages in provider.requests)


@pytest.mark.asyncio
async def test_playbook_unavailable_does_not_stop_question_generation(tmp_path):
    service = StructuredLLMService(MockLLMProvider(), playbook=InterviewPlaybook(Settings(playbook_dir=tmp_path)))
    question, _ = await service.generate_question("Current question number: 1")
    assert question.question
