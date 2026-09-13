"""Inventory service -- business logic (Phase 2).

Stock rules live here and are deterministic: quantity can never go below zero
and stock can never be consumed beyond what is on hand. Both rules are also
backed by database constraints (spec 18). Every write is audited (spec 14) and
verified by re-reading the row (spec 15).

Spec reference: sections 7.6, 9, 14, 15, 18.
"""

from __future__ import annotations

import uuid
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.inventory.models import InventoryItem
from domains.inventory.repository import InventoryRepository
from domains.inventory.schemas import (
    InventoryItemCreate,
    InventoryItemUpdate,
)

_ITEM_FIELDS = (
    "name",
    "category",
    "unit",
    "min_quantity",
    "location",
    "notes",
)


class InventoryError(Exception):
    """Domain error for invalid inventory operations."""


class InventoryService:
    """Coordinates the inventory repository, stock rules, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.items = InventoryRepository(session)

    # ---- Reads ----
    async def get_item(self, item_id: uuid.UUID) -> InventoryItem:
        item = await self.items.get(item_id)
        if item is None:
            raise InventoryError(f"inventory item not found: {item_id}")
        return item

    async def list_items(
        self, *, category: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[InventoryItem]:
        return await self.items.list_filtered(
            category=category, limit=limit, offset=offset
        )

    async def low_stock_items(self, *, limit: int = 100) -> list[InventoryItem]:
        """Items at or below their minimum quantity (SQL-side filter, spec 9)."""
        return await self.items.list_low_stock(limit=limit)

    # ---- Writes ----
    async def add_item(self, data: InventoryItemCreate) -> InventoryItem:
        item = InventoryItem(
            name=data.name,
            category=data.category,
            quantity=data.quantity,
            unit=data.unit,
            min_quantity=data.min_quantity,
            location=data.location,
            notes=data.notes,
            extra_data={},
        )
        await self.items.add(item)
        return await self._verify_and_audit(
            item,
            action="inventory.add_item",
            arguments=data.model_dump(mode="json"),
            expected={
                "name": data.name,
                "quantity": data.quantity,
                "unit": data.unit,
                "min_quantity": data.min_quantity,
            },
            changed={"name": data.name, "quantity": data.quantity},
        )

    async def update_item(
        self, item_id: uuid.UUID, data: InventoryItemUpdate
    ) -> InventoryItem:
        """Apply a partial update (a ``None`` field means "not supplied")."""
        item = await self.get_item(item_id)
        changed = self._apply_update(item, data)
        if not changed:
            raise InventoryError("no updatable fields supplied")
        await self.session.flush()
        return await self._verify_and_audit(
            item,
            action="inventory.update_item",
            arguments={"item_id": str(item_id), **data.model_dump(mode="json")},
            expected={field: getattr(item, field) for field in changed},
            changed=changed,
        )

    async def set_quantity(self, item_id: uuid.UUID, quantity: int) -> InventoryItem:
        """Set an absolute quantity (stocktake corrections)."""
        if quantity < 0:
            raise InventoryError("quantity must not be negative")
        item = await self.get_item(item_id)
        item.quantity = quantity
        await self.session.flush()
        return await self._verify_and_audit(
            item,
            action="inventory.set_quantity",
            arguments={"item_id": str(item_id), "quantity": quantity},
            expected={"quantity": quantity},
            changed={"quantity": quantity},
        )

    async def adjust_quantity(self, item_id: uuid.UUID, delta: int) -> InventoryItem:
        """Apply a signed adjustment; the result may never be negative."""
        item = await self.get_item(item_id)
        new_quantity = item.quantity + delta
        if new_quantity < 0:
            raise InventoryError(
                f"adjustment would drive quantity negative "
                f"({item.quantity} {item.unit} on hand, delta {delta})"
            )
        item.quantity = new_quantity
        await self.session.flush()
        return await self._verify_and_audit(
            item,
            action="inventory.adjust_quantity",
            arguments={"item_id": str(item_id), "delta": delta},
            expected={"quantity": new_quantity},
            changed={"quantity": new_quantity, "delta": delta},
        )

    async def consume_item(self, item_id: uuid.UUID, quantity: int) -> InventoryItem:
        """Remove ``quantity`` from stock (used/consumed)."""
        if quantity <= 0:
            raise InventoryError("consume quantity must be positive")
        item = await self.get_item(item_id)
        if item.quantity < quantity:
            raise InventoryError(
                f"insufficient stock: {item.quantity} {item.unit} on hand, "
                f"{quantity} requested"
            )
        return await self.adjust_quantity(item_id, -quantity)

    async def restock_item(self, item_id: uuid.UUID, quantity: int) -> InventoryItem:
        """Add ``quantity`` to stock."""
        if quantity <= 0:
            raise InventoryError("restock quantity must be positive")
        await self.get_item(item_id)
        return await self.adjust_quantity(item_id, quantity)

    async def delete_item(self, item_id: uuid.UUID) -> dict[str, str]:
        """Hard-delete an item. Destructive -> high-risk permission at tool level."""
        item = await self.get_item(item_id)
        name = item.name
        await self.session.delete(item)
        await self.session.flush()
        if await self.items.exists(item_id):
            await write_audit(
                self.session,
                action="inventory.delete_item",
                source=self.source,
                entity_type="inventory_item",
                entity_id=item_id,
                arguments={"item_id": str(item_id)},
                result={"error": "verification_failed"},
                success=False,
            )
            raise InventoryError("item deletion verification failed: row still present")
        await write_audit(
            self.session,
            action="inventory.delete_item",
            source=self.source,
            entity_type="inventory_item",
            entity_id=item_id,
            arguments={"item_id": str(item_id)},
            result={"deleted": True, "name": name},
        )
        return {"item_id": str(item_id), "name": name}

    # ---- Internals ----
    def _apply_update(
        self, item: InventoryItem, data: InventoryItemUpdate
    ) -> dict[str, object]:
        changed: dict[str, object] = {}
        for field in _ITEM_FIELDS:
            value = getattr(data, field)
            if value is None or getattr(item, field) == value:
                continue
            setattr(item, field, value)
            changed[field] = value
        return changed

    async def _verify_and_audit(
        self,
        item: InventoryItem,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
    ) -> InventoryItem:
        """Re-read the row from the DB, compare to intent, then audit (spec 15)."""
        await self.session.refresh(item)
        actual = {field: getattr(item, field) for field in expected}
        if actual != expected:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="inventory_item",
                entity_id=item.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in expected.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                },
                success=False,
            )
            raise InventoryError(
                f"inventory verification failed after write: "
                f"expected {expected}, found {actual}"
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="inventory_item",
            entity_id=item.id,
            arguments=arguments,
            result={
                "item_id": str(item.id),
                "changed": changed,
                "quantity": item.quantity,
            },
        )
        return item
