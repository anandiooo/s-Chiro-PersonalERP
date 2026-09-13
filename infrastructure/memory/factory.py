"""Memory store factory (Phase 5).

Memory is opt-in (``CHIRO_MEMORY_ENABLED``): with it off, the agent runs without
memory rather than pretending to have any (spec 34). The store needs a session,
so it is built per request.

Spec reference: sections 10, 11.
"""

from __future__ import annotations

from core.config import Settings, get_settings
from infrastructure.memory.embeddings import HashingEmbedder
from infrastructure.memory.store import SqlMemoryStore
from sqlalchemy.ext.asyncio import AsyncSession

from agent.memory.base import MemoryStore


def build_memory_store(
    session: AsyncSession, *, settings: Settings | None = None, source: str = "agent"
) -> MemoryStore | None:
    """Return a memory store bound to ``session``, or ``None`` when disabled."""
    settings = settings or get_settings()
    if not settings.memory_enabled:
        return None
    return SqlMemoryStore(
        session,
        embedder=HashingEmbedder(),
        source=source,
        use_pgvector=settings.memory_pgvector,
    )
