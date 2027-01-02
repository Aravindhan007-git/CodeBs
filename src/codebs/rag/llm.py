"""Pluggable LLM client interface and OpenAI-compatible HTTP implementation."""

from typing import Protocol

import httpx


class LLMError(RuntimeError):
    """Base error for LLM generation failures."""


class LLMUpstreamError(LLMError):
    """Raised when the LLM provider returns an error or invalid response."""


class LLMClient(Protocol):
    """Minimal chat-completion interface for grounded RAG generation."""

    def generate(self, *, system: str, user: str) -> str: ...


class OpenAICompatibleClient:
    """Calls any ``/chat/completions`` endpoint (OpenAI, Groq, Gemini, Ollama)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        http_client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._client = http_client

    def generate(self, *, system: str, user: str) -> str:
        payload = {
            "model": self._model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._client is not None:
                response = self._client.post(
                    self._endpoint, json=payload, headers=headers
                )
            else:
                with httpx.Client(timeout=60.0) as client:
                    response = client.post(
                        self._endpoint, json=payload, headers=headers
                    )
        except httpx.HTTPError as exc:
            raise LLMUpstreamError(f"LLM request failed: {exc}") from exc

        if response.status_code >= 400:
            raise LLMUpstreamError(
                f"LLM provider returned HTTP {response.status_code}."
            )

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMUpstreamError("Unexpected response format from LLM provider.") from exc

        if not isinstance(content, str):
            raise LLMUpstreamError("LLM response content is not a string.")
        return content.strip()
