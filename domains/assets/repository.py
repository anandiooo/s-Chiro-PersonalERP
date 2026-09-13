"""Asset repository (Phase 2).

Summary figures are aggregated in SQL so the agent receives a few numbers
instead of every asset row (spec section 9). ``sum()`` over ``Numeric`` is
dialect-stable and returns ``Decimal``.

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

from decimal import Decimal

from core.repository import BaseRepository
from sqlalchemy import func, select

from domains.assets.models import Asset, AssetCategory


class AssetRepository(BaseRepository[Asset]):
    """Queries for assets."""

    model = Asset

    async def list_filtered(
        self, *, category: AssetCategory | None = None, limit: int = 100, offset: int = 0
    ) -> list[Asset]:
        stmt = select(Asset)
        if category is not None:
            stmt = stmt.where(Asset.category == category)
        stmt = stmt.order_by(Asset.name.asc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def totals(self) -> tuple[int, Decimal | None, Decimal | None]:
        """Return ``(count, sum(purchase_price), sum(current_value))``."""
        result = await self.session.execute(
            select(
                func.count(),
                func.sum(Asset.purchase_price),
                func.sum(Asset.current_value),
            )
        )
        count, purchase, current = result.one()
        return (
            int(count),
            Decimal(purchase) if purchase is not None else None,
            Decimal(current) if current is not None else None,
        )

    async def count_by_category(self) -> dict[str, int]:
        result = await self.session.execute(
            select(Asset.category, func.count()).group_by(Asset.category)
        )
        return {category.value: count for category, count in result.all()}
