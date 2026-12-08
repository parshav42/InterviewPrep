from typing import Any

import httpx

from app.core.config import Settings
from app.services.llm.base import LLMResult
from app.services.llm.openai_compatible_provider import OpenAICompatibleProvider


class GroqProvider(OpenAICompatibleProvider):
    provider_name = "groq"
    requires_api_key = True
    requires_listed_model = True
    completion_token_field = "max_completion_tokens"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.groq_api_key
        super().__init__(
            settings, client,
            base_url="https://api.groq.com/openai",
            api_key=api_key.get_secret_value().strip() if api_key else None,
            model=settings.groq_model,
            max_tokens=settings.groq_max_tokens,
        )

    async def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> LLMResult:
        if self.model in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
            kwargs.setdefault("reasoning_effort", "low")
            kwargs.setdefault("include_reasoning", False)
        return await super().generate(messages, **kwargs)
