"""Inventory agent tools (Phase 2).

Concrete ``Tool`` subclasses that call ``InventoryService`` -- never repositories
or SQL (spec RULES 2, 6).

``inventory.remove_inventory`` means "consume stock" (spec 7.6), not deleting the
item; the destructive delete lives behind ``AUTONOMOUS`` on the service/API and
is deliberately not exposed to the agent as a casual tool.

Spec reference: sections 7.6, 12, 13.
"""

from __future__ import annotations

import uuid
from typing import Any

from domains.inventory.schemas import InventoryItemCreate
from domains.inventory.service import InventoryService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool
from agent.tools.serializers import inventory_dict


class AddInventoryArgs(BaseModel):
    """Input schema for inventory.add_inventory."""

    name: str = Field(min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    quantity: int = Field(default=1, ge=0)
    unit: str = Field(default="pcs", min_length=1, max_length=24)
    min_quantity: int = Field(default=0, ge=0)
    location: str | None = Field(default=None, max_length=120)


class AddInventoryTool(Tool[AddInventoryArgs]):
    name = "inventory.add_inventory"
    description = "Add a stock item (or a new batch of an existing item)."
    input_model = AddInventoryArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = InventoryService(session, source=source)

    async def _run(self, args: AddInventoryArgs) -> dict[str, Any]:
        item = await self._service.add_item(
            InventoryItemCreate(
                name=args.name,
                category=args.category,
                quantity=args.quantity,
                unit=args.unit,
                min_quantity=args.min_quantity,
                location=args.location,
            )
        )
        return {"success": True, **inventory_dict(item)}


class ListInventoryArgs(BaseModel):
    """Input schema for inventory.list_inventory."""

    category: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=20, ge=1, le=100)


class ListInventoryTool(Tool[ListInventoryArgs]):
    name = "inventory.list_inventory"
    description = "List stock items, optionally filtered by category."
    input_model = ListInventoryArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = InventoryService(session, source=source)

    async def _run(self, args: ListInventoryArgs) -> dict[str, Any]:
        items = await self._service.list_items(category=args.category, limit=args.limit)
        return {
            "success": True,
            "count": len(items),
            "items": [inventory_dict(i) for i in items],
        }


class RemoveInventoryArgs(BaseModel):
    """Input schema for inventory.remove_inventory (consume stock)."""

    item_id: uuid.UUID
    quantity: int = Field(gt=0, description="How many units to take out of stock.")


class RemoveInventoryTool(Tool[RemoveInventoryArgs]):
    name = "inventory.remove_inventory"
    description = (
        "Take stock out of inventory (used/consumed). Refuses to go below zero."
    )
    input_model = RemoveInventoryArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = InventoryService(session, source=source)

    async def _run(self, args: RemoveInventoryArgs) -> dict[str, Any]:
        item = await self._service.consume_item(args.item_id, args.quantity)
        return {"success": True, **inventory_dict(item)}


class UpdateQuantityArgs(BaseModel):
    """Input schema for inventory.update_quantity (absolute set)."""

    item_id: uuid.UUID
    quantity: int = Field(ge=0, description="New absolute quantity on hand.")


class UpdateQuantityTool(Tool[UpdateQuantityArgs]):
    name = "inventory.update_quantity"
    description = "Set the absolute quantity of a stock item (e.g. after a stocktake)."
    input_model = UpdateQuantityArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = InventoryService(session, source=source)

    async def _run(self, args: UpdateQuantityArgs) -> dict[str, Any]:
        item = await self._service.set_quantity(args.item_id, args.quantity)
        return {"success": True, **inventory_dict(item)}


class LowStockItemsArgs(BaseModel):
    """Input schema for inventory.low_stock_items."""

    limit: int = Field(default=20, ge=1, le=100)


class LowStockItemsTool(Tool[LowStockItemsArgs]):
    name = "inventory.low_stock_items"
    description = "List items at or below their minimum quantity."
    input_model = LowStockItemsArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = InventoryService(session, source=source)

    async def _run(self, args: LowStockItemsArgs) -> dict[str, Any]:
        items = await self._service.low_stock_items(limit=args.limit)
        return {
            "success": True,
            "count": len(items),
            "items": [inventory_dict(i) for i in items],
        }
