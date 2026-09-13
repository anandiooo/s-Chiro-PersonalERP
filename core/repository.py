"""Generic async repository base (Phase 0).

Repositories encapsulate data access. Services depend on repositories; routers
and agent tools never touch repositories or SQL directly (spec RULES 2, 6).

Spec reference: sections 6, 18, 36.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.db_base import Base


class BaseRepository[ModelT: Base]:
    """Async CRUD primitives shared by all domain repositories."""

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, entity: ModelT) -> ModelT:
        """Persist a new entity and flush so its PK is populated."""
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def get(self, entity_id: uuid.UUID) -> ModelT | None:
        """Return an entity by primary key, or ``None``."""
        return await self.session.get(self.model, entity_id)

    async def list(self, limit: int = 100, offset: int = 0) -> list[ModelT]:
        """Return a page of entities."""
        result = await self.session.execute(
            select(self.model).limit(limit).offset(offset)
        )
        return list(result.scalars().all())

    async def exists(self, entity_id: uuid.UUID) -> bool:
        """Return whether a row with this primary key exists, read from the database.

        Deliberately a direct ``SELECT`` rather than ``session.get``: after a
        delete, the identity map can still answer from memory, which would make
        this useless as post-delete verification (spec 15).

        ``self.model`` is typed loosely because ``Base`` carries no columns of its
        own -- the primary key comes from ``UUIDPrimaryKeyMixin``.
        """
        model: Any = self.model
        result = await self.session.execute(
            select(model.id).where(model.id == entity_id)
        )
        return result.scalar_one_or_none() is not None
