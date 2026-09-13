"""Memory store abstraction (Phase 5 contract).

Memory holds contextual knowledge (preferences, decisions, goals, context,
conversation summaries) -- NOT authoritative ERP facts (spec RULE 1). Retrieval
is selective. A pgvector-backed implementation arrives in Phase 5.

Spec reference: sections 11, 36 (RULE 1).
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass


class MemoryType(enum.StrEnum):
    """Categories of stored memory."""

    PREFERENCE = "preference"
    FACT = "fact"
    DECISION = "decision"
    GOAL = "goal"
    CONTEXT = "context"
    CONVERSATION_SUMMARY = "conversation_summary"


@dataclass(frozen=True)
class MemoryItem:
    """A single retrievable memory."""

    content: str
    memory_type: MemoryType
    score: float | None = None


class MemoryStore(ABC):
    """Abstract memory store; implementations back this with pgvector."""

    @abstractmethod
    async def add(self, content: str, memory_type: MemoryType) -> None:
        """Persist a memory item."""
        raise NotImplementedError

    @abstractmethod
    async def search(self, query: str, *, limit: int = 5) -> list[MemoryItem]:
        """Return the most relevant memories for a query (selective retrieval)."""
        raise NotImplementedError
