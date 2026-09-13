"""Memory store implementations (Phase 5).

``SqlMemoryStore`` backs the ``MemoryStore`` contract with the ``memories`` table.
Retrieval is *selective*: a small top-k, never the whole store (spec section 11).

Similarity search uses pgvector's cosine distance only when the embedding column
is a native vector -- that is, when ``CHIRO_MEMORY_PGVECTOR`` is on AND the
dialect is PostgreSQL. Otherwise it falls back to cosine similarity computed in
Python over a bounded window of recent memories: correct, just not indexed, and
clearly documented rather than silently different.

Spec reference: sections 11, 18, 36 (RULE 1).
"""

from __future__ import annotations

from core.config import get_settings
from core.logging import get_logger
from infrastructure.memory.embeddings import Embedder, HashingEmbedder, cosine_similarity
from infrastructure.memory.models import MemoryRecord
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.memory.base import MemoryItem, MemoryStore, MemoryType

logger = get_logger("chiro.memory")

# Bound for the non-pgvector fallback scan (a personal store stays small).
_FALLBACK_SCAN_LIMIT = 500


class SqlMemoryStore(MemoryStore):
    """Memory store persisted in the database."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        embedder: Embedder | None = None,
        source: str = "agent",
        use_pgvector: bool | None = None,
    ) -> None:
        self.session = session
        self.embedder = embedder or HashingEmbedder()
        self.source = source
        # Defaults to the configured mode; overridable for tests and for callers
        # that know which schema they were migrated against.
        self.use_pgvector = (
            get_settings().memory_pgvector if use_pgvector is None else use_pgvector
        )

    async def add(
        self,
        content: str,
        memory_type: MemoryType,
        *,
        conversation_id: str | None = None,
    ) -> None:
        """Persist a memory item. Empty content is ignored, not stored."""
        text = (content or "").strip()
        if not text:
            return
        record = MemoryRecord(
            content=text,
            memory_type=memory_type,
            embedding=self.embedder.embed(text),
            source=self.source,
            conversation_id=conversation_id,
        )
        self.session.add(record)
        await self.session.flush()
        logger.info("memory.add", extra={"memory_type": memory_type.value})

    async def search(
        self, query: str, *, limit: int = 5, memory_type: MemoryType | None = None
    ) -> list[MemoryItem]:
        """Return the most relevant memories for ``query`` (top-k only)."""
        text = (query or "").strip()
        if not text or limit <= 0:
            return []
        vector = self.embedder.embed(text)

        if self._uses_native_pgvector():
            return await self._search_native(vector, limit=limit, memory_type=memory_type)
        return await self._search_in_python(vector, limit=limit, memory_type=memory_type)

    # ---- Internals ----
    def _uses_native_pgvector(self) -> bool:
        """True only when the column really is a vector and we are on PostgreSQL.

        Both conditions matter: the setting alone would emit ``<=>`` against a
        JSONB column, and the dialect alone would emit it against a schema that
        was migrated without the extension.
        """
        if not self.use_pgvector:
            return False
        try:
            bind = self.session.get_bind()
            return getattr(bind.dialect, "name", "") == "postgresql"
        except Exception:  # noqa: BLE001 - fall back to the portable path
            return False

    async def _search_native(
        self,
        vector: list[float],
        *,
        limit: int,
        memory_type: MemoryType | None,
    ) -> list[MemoryItem]:
        distance = MemoryRecord.embedding.cosine_distance(vector).label("distance")
        stmt = select(MemoryRecord, distance)
        if memory_type is not None:
            stmt = stmt.where(MemoryRecord.memory_type == memory_type)
        stmt = stmt.order_by(distance.asc()).limit(limit)

        rows = (await self.session.execute(stmt)).all()
        return [
            MemoryItem(
                content=record.content,
                memory_type=record.memory_type,
                score=1.0 - float(distance_value),
            )
            for record, distance_value in rows
        ]

    async def _search_in_python(
        self,
        vector: list[float],
        *,
        limit: int,
        memory_type: MemoryType | None,
    ) -> list[MemoryItem]:
        stmt = select(MemoryRecord)
        if memory_type is not None:
            stmt = stmt.where(MemoryRecord.memory_type == memory_type)
        stmt = stmt.order_by(MemoryRecord.created_at.desc()).limit(_FALLBACK_SCAN_LIMIT)
        records = list((await self.session.execute(stmt)).scalars().all())

        scored = [
            (
                cosine_similarity(vector, list(record.embedding or [])),
                record,
            )
            for record in records
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            MemoryItem(
                content=record.content, memory_type=record.memory_type, score=score
            )
            for score, record in scored[:limit]
        ]
