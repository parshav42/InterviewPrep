from app.core.config import get_settings
from app.services.interview_playbook import get_interview_playbook
from app.services.llm.service import get_llm_service
from app.services.llm.structured_service import StructuredLLMService
from app.services.public_web_search import get_public_web_search


def get_structured_llm_service() -> StructuredLLMService:
    settings = get_settings()
    playbook = get_interview_playbook() if settings.playbook_rag_enabled and settings.llm_provider != "mock" else None
    web_search = get_public_web_search() if settings.interview_web_search_enabled and settings.llm_provider != "mock" else None
    return StructuredLLMService(get_llm_service().provider, playbook=playbook, web_search=web_search)
