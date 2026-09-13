"""Inventory repository (Phase 2).

Low-stock detection happens in SQL (``quantity <= min_quantity``) so the agent
only ever receives the rows that matter (spec section 9).

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

from core.repository import BaseRepository
from sqlalchemy import select

from domains.inventory.models import InventoryItem


class InventoryRepository(BaseRepository[InventoryItem]):
    """Queries for inventory items."""

    model = InventoryItem

    async def list_filtered(
        self, *, category: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[InventoryItem]:
        stmt = select(InventoryItem)
        if category is not None:
            stmt = stmt.where(InventoryItem.category == category)
        stmt = stmt.order_by(InventoryItem.name.asc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_low_stock(self, *, limit: int = 100) -> list[InventoryItem]:
        """Items at or below their minimum quantity."""
        result = await self.session.execute(
            select(InventoryItem)
            .where(InventoryItem.quantity <= InventoryItem.min_quantity)
            .order_by(InventoryItem.name.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def find_by_name(self, name: str) -> InventoryItem | None:
        """Case-insensitive exact-name lookup (used for de-duplication checks)."""
        result = await self.session.execute(
            select(InventoryItem).where(InventoryItem.name.ilike(name))
        )
        return result.scalars().first()
