import httpx

from app.core.config import Settings, get_settings
from app.services.llm.openai_compatible_provider import LLMProviderError as LLMProviderError
from app.services.llm.openai_compatible_provider import OpenAICompatibleProvider


class QwenProvider(OpenAICompatibleProvider):
    """Remote adapter for vLLM/TGI gateways serving Qwen3-8B."""

    provider_name = "qwen_remote"

    def __init__(self, settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> None:
        settings = settings or get_settings()
        super().__init__(
            settings, client, base_url=settings.llm_base_url or "", api_key=settings.llm_api_key,
            model=settings.llm_model, max_tokens=settings.llm_max_tokens,
        )
