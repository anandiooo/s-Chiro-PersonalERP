"""LLM provider abstraction (Phase 3 contract).

Chiro depends on this interface, never a concrete vendor, so providers
(free-tier, paid, local) are swappable via configuration (spec RULE 10).
Concrete implementations arrive in Phase 3; methods raise ``NotImplementedError``.

Spec reference: sections 10, 36 (RULE 10).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    """A single chat message."""

    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class Completion:
    """A provider completion result."""

    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(ABC):
    """Abstract base every LLM provider must implement."""

    @abstractmethod
    async def complete(self, prompt: str, *, model: str | None = None) -> Completion:
        """Return a completion for a single prompt."""
        raise NotImplementedError

    @abstractmethod
    async def chat(self, messages: list[Message], *, model: str | None = None) -> Completion:
        """Return a completion for a chat message list."""
        raise NotImplementedError
