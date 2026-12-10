from contextlib import asynccontextmanager
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.services.llm.base import LLMResult


class LLMProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, error_type: str = "provider_error") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type


class OpenAICompatibleProvider:
    provider_name: str
    requires_api_key = False
    requires_listed_model = False
    completion_token_field = "max_tokens"

    def __init__(
        self, settings: Settings, client: httpx.AsyncClient | None, *,
        base_url: str, api_key: str | None, model: str, max_tokens: int,
    ) -> None:
        self.settings = settings
        self._client = client
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens

    @asynccontextmanager
    async def reuse_connections(self):
        if self._client is not None:
            yield
            return
        async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
            self._client = client
            try:
                yield
            finally:
                self._client = None

    def _endpoint(self, path: str) -> str:
        if not self.base_url:
            raise LLMProviderError("Remote LLM endpoint is not configured", error_type="not_configured")
        return f"{self.base_url}{path}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        elif self.requires_api_key:
            raise LLMProviderError("Remote LLM API key is not configured", error_type="not_configured")
        return headers

    async def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> LLMResult:
        kwargs.pop("response_schema", None)
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.settings.llm_temperature,
            self.completion_token_field: self.max_tokens,
            **kwargs,
        }
        started = time.perf_counter()
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds)
        try:
            try:
                response = await client.post(self._endpoint("/v1/chat/completions"), headers=self._headers(), json=payload)
                response.raise_for_status()
            except httpx.TimeoutException as exc:
                raise LLMProviderError("Remote LLM request timed out", error_type="timeout") from exc
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                error_type = "rate_limited" if status_code == 429 else "provider_unavailable" if status_code >= 500 else "provider_error"
                raise LLMProviderError("Remote LLM request failed", status_code=status_code, error_type=error_type) from exc
            except httpx.HTTPError as exc:
                raise LLMProviderError("Remote LLM network request failed", error_type="network_error") from exc
            body = response.json()
            choice = body["choices"][0]
            text = (choice.get("message") or {}).get("content") or choice.get("text")
            if not isinstance(text, str) or not text.strip():
                raise LLMProviderError("Remote LLM returned no content", error_type="invalid_response")
            usage = body.get("usage") or {}
            return LLMResult(
                text=text.strip(),
                input_tokens=int(usage.get("prompt_tokens", 0) or 0),
                output_tokens=int(usage.get("completion_tokens", 0) or 0),
                model=str(body.get("model") or self.model),
                provider=self.provider_name,
                latency_ms=round((time.perf_counter() - started) * 1000),
                raw=body,
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMProviderError("Remote LLM returned an invalid completion", error_type="invalid_response") from exc
        finally:
            if owns_client:
                await client.aclose()

    async def health(self) -> bool:
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=min(self.settings.llm_timeout_seconds, 10.0))
        try:
            response = await client.get(
                self._endpoint("/v1/models"), headers=self._headers(), timeout=min(self.settings.llm_timeout_seconds, 10.0),
            )
            return response.is_success and self._model_available(response)
        except (LLMProviderError, httpx.HTTPError, ValueError):
            return False
        finally:
            if owns_client:
                await client.aclose()

    def _model_available(self, response: httpx.Response) -> bool:
        if not self.requires_listed_model:
            return True
        body = response.json()
        models = body.get("data") if isinstance(body, dict) else None
        return isinstance(models, list) and any(
            isinstance(model, dict) and model.get("id") == self.model for model in models
        )
