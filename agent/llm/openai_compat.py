"""OpenAI-compatible HTTP provider (Phase 3).

One implementation covers every provider that speaks the OpenAI chat-completions
shape: OpenAI, Groq, OpenRouter, Together, DeepSeek, and local servers such as
Ollama or LM Studio (point ``CHIRO_LLM_BASE_URL`` at them).

The API key is read from configuration and is never logged (spec 25).

Spec reference: sections 10, 16, 25.
"""

from __future__ import annotations

from typing import Any

import httpx
from core.logging import get_logger

from agent.llm.base import Completion, LLMProvider, Message
from agent.llm.errors import (
    LLMConfigurationError,
    LLMRateLimitError,
    LLMResponseError,
    LLMUnavailableError,
)

logger = get_logger("chiro.llm")

_DEFAULT_MAX_OUTPUT_TOKENS = 1024


class OpenAICompatProvider(LLMProvider):
    """Chat-completions provider over ``httpx``."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 30.0,
        max_output_tokens: int = _DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        if not model:
            raise LLMConfigurationError(
                "no model configured (set CHIRO_LLM_MODEL)"
            )
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._max_output_tokens = max_output_tokens

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def complete(self, prompt: str, *, model: str | None = None) -> Completion:
        return await self.chat([Message(role="user", content=prompt)], model=model)

    async def chat(
        self, messages: list[Message], *, model: str | None = None
    ) -> Completion:
        """Send a chat request and normalize the response.

        Errors are mapped to the ``agent.llm.errors`` hierarchy so callers can
        decide policy (rate limits are worth a careful retry; a malformed
        response is not).
        """
        payload: dict[str, Any] = {
            "model": model or self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": self._max_output_tokens,
        }
        url = f"{self._base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(url, json=payload, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError(f"LLM request timed out after {self._timeout}s") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"LLM request failed: {exc}") from exc

        if response.status_code == 429:
            raise LLMRateLimitError("LLM provider rate limit reached")
        if response.status_code >= 400:
            # Never echo request headers/keys; the body may contain the provider's
            # error text only.
            raise LLMUnavailableError(
                f"LLM provider returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )

        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMResponseError(f"malformed LLM response: {exc}") from exc

        usage = data.get("usage") or {}
        logger.info(
            "llm.completion",
            extra={
                "model": data.get("model", payload["model"]),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            },
        )
        return Completion(
            text=text,
            model=data.get("model", payload["model"]),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )
