"""Memory ORM model (Phase 5).

Memory holds CONTEXT -- preferences, decisions, goals, conversation summaries --
never authoritative ERP facts (spec RULE 1). The table therefore stays separate
from the domain tables and is only ever read through the ``MemoryStore``
abstraction.

The embedding column is a real ``pgvector`` vector only when
``CHIRO_MEMORY_PGVECTOR`` is on; otherwise it is JSONB on PostgreSQL and plain
JSON elsewhere. That keeps the core ERP schema installable on a server without
the ``vector`` extension, while leaving the native indexed path available.

Spec reference: sections 11, 18, 36 (RULE 1).
"""

from __future__ import annotations

from typing import Any

from core.config import get_settings
from core.db_base import BaseModel, enum_values
from infrastructure.memory.embeddings import MEMORY_VECTOR_DIM
from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Enum, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeEngine

from agent.memory.base import MemoryType


def embedding_column_type(use_pgvector: bool) -> TypeEngine[Any]:
    """Return the embedding column type for the requested storage mode.

    A function rather than an inline conditional so both branches are directly
    testable without re-importing the module with a different environment.
    """
    if use_pgvector:
        return JSON().with_variant(Vector(MEMORY_VECTOR_DIM), "postgresql")
    return JSON().with_variant(JSONB(), "postgresql")


# Resolved once at import from the same setting the migrations read, so the ORM
# and the schema can never disagree about how the embedding is stored.
EMBEDDING_TYPE = embedding_column_type(get_settings().memory_pgvector)


class MemoryRecord(BaseModel):
    """A single stored memory with its embedding."""

    __tablename__ = "memories"

    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_type: Mapped[MemoryType] = mapped_column(
        Enum(MemoryType, name="memory_type", values_callable=enum_values),
        nullable=False,
        default=MemoryType.CONTEXT,
    )
    # vector(64) when pgvector is enabled, otherwise JSONB on PostgreSQL and
    # plain JSON on other dialects (the SQLite test database).
    embedding: Mapped[list[float]] = mapped_column(EMBEDDING_TYPE, nullable=False)
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    __table_args__ = (
        Index("ix_memories_memory_type", "memory_type"),
        Index("ix_memories_conversation_id", "conversation_id"),
    )
