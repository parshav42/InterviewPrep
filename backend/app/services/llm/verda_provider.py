from typing import Any

import httpx

from app.core.config import Settings
from app.services.llm.base import LLMResult
from app.services.llm.openai_compatible_provider import OpenAICompatibleProvider


class VerdaProvider(OpenAICompatibleProvider):
    provider_name = "verda"
    requires_api_key = True

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        api_key = settings.verda_inference_api_key
        super().__init__(
            settings, client,
            base_url="https://inference.verda.com",
            api_key=api_key.get_secret_value().strip() if api_key else None,
            model=settings.verda_model,
            max_tokens=settings.verda_max_tokens,
        )

    async def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> LLMResult:
        kwargs.setdefault("reasoning_effort", "none")
        return await super().generate(messages, **kwargs)

    def _model_available(self, response: httpx.Response) -> bool:
        body = response.json()
        models = body.get("data") if isinstance(body, dict) else None
        return isinstance(models, list) and any(
            isinstance(model, dict) and model.get("id") == self.model for model in models
        )
