"""Deterministic mock LLM provider (Phase 3).

Purpose: let the agent, its nodes and its tests run end-to-end with NO network
and NO cost (spec 19: tests must not depend on paid APIs). Responses are scripted
by the test, or derived from a simple rule.

It is also useful in development: ``CHIRO_LLM_PROVIDER=mock`` gives a working
agent that echoes structured results without any credentials.

Spec reference: sections 10, 19.
"""

from __future__ import annotations

from collections.abc import Callable

from agent.llm.base import Completion, LLMProvider, Message


class MockLLMProvider(LLMProvider):
    """A scripted provider.

    ``responses`` is consumed in order; once exhausted, ``fallback`` is used (by
    default: a deterministic summary of the last user message). Every call is
    recorded in ``calls`` so tests can assert on prompt construction without
    asserting on prose.
    """

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        model: str = "mock",
        fallback: Callable[[list[Message]], str] | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._model = model
        self._fallback = fallback or self._default_fallback
        self.calls: list[list[Message]] = []

    @staticmethod
    def _default_fallback(messages: list[Message]) -> str:
        """Deterministic, human-readable echo of the last user message."""
        for message in reversed(messages):
            if message.role == "user":
                return f"(mock) {message.content}"
        return "(mock) no input"

    async def complete(self, prompt: str, *, model: str | None = None) -> Completion:
        return await self.chat([Message(role="user", content=prompt)], model=model)

    async def chat(
        self, messages: list[Message], *, model: str | None = None
    ) -> Completion:
        self.calls.append(list(messages))
        text = self._responses.pop(0) if self._responses else self._fallback(messages)
        prompt_chars = sum(len(m.content) for m in messages)
        return Completion(
            text=text,
            model=model or self._model,
            # A rough, deterministic char-based estimate -- good enough to assert
            # that token accounting is wired through.
            prompt_tokens=prompt_chars // 4,
            completion_tokens=len(text) // 4,
        )
