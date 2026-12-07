import time
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.services.llm.base import LLMResult
from app.services.llm.qwen_provider import LLMProviderError


class OllamaProvider:
    def __init__(self, settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = client

    def _endpoint(self, path: str) -> str:
        base_url = self.settings.ollama_base_url.strip().rstrip("/")
        if not base_url or not self.settings.ollama_model.strip():
            raise LLMProviderError("Ollama host and model must be configured", error_type="not_configured")
        return f"{base_url}{path}"

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        response_schema: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResult:
        payload = {
            "model": self.settings.ollama_model.strip(),
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "temperature": self.settings.llm_temperature,
                "num_predict": self.settings.llm_max_tokens,
                "num_ctx": self.settings.ollama_num_ctx,
            },
        }
        if response_schema is not None:
            payload["format"] = response_schema
        elif response_format and response_format.get("type") == "json_object":
            payload["format"] = "json"

        started = time.perf_counter()
        client = self._client or httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds, trust_env=False)
        try:
            response = await client.post(self._endpoint("/api/chat"), json=payload)
            response.raise_for_status()
            body = response.json()
            content = body["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Empty model response")
            return LLMResult(
                text=content.strip(),
                input_tokens=int(body.get("prompt_eval_count") or 0),
                output_tokens=int(body.get("eval_count") or 0),
                model=body.get("model") or self.settings.ollama_model,
                provider="ollama",
                latency_ms=round((time.perf_counter() - started) * 1000),
                raw=body,
            )
        except httpx.TimeoutException as exc:
            raise LLMProviderError("Ollama request timed out", error_type="timeout") from exc
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            if status_code == 404:
                raise LLMProviderError("Ollama model was not found", status_code=status_code, error_type="model_not_found") from exc
            error_type = "provider_unavailable" if status_code >= 500 else "provider_error"
            raise LLMProviderError("Ollama request failed", status_code=status_code, error_type=error_type) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError("Ollama network request failed", error_type="network_error") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise LLMProviderError("Ollama returned an invalid chat response", error_type="invalid_response") from exc
        finally:
            if self._client is None:
                await client.aclose()

    async def health(self) -> bool:
        name = self.settings.ollama_model.strip()
        if ":" not in name.rsplit("/", 1)[-1]:
            name += ":latest"
        client = self._client or httpx.AsyncClient(timeout=min(self.settings.llm_timeout_seconds, 10.0), trust_env=False)
        try:
            response = await client.get(self._endpoint("/api/tags"))
            response.raise_for_status()
            models = response.json()["models"]
            return isinstance(models, list) and any(
                isinstance(model, dict) and name in (model.get("name"), model.get("model")) for model in models
            )
        except (LLMProviderError, httpx.HTTPError, KeyError, TypeError, ValueError):
            return False
        finally:
            if self._client is None:
                await client.aclose()
