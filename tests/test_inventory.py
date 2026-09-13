"""Tests for the Inventory domain (service + tools + HTTP)."""

from __future__ import annotations

import pytest
from core.audit import AuditLog
from domains.inventory.schemas import InventoryItemCreate, InventoryItemUpdate
from domains.inventory.service import InventoryError, InventoryService
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.inventory.tools import (
    AddInventoryTool,
    ListInventoryTool,
    LowStockItemsTool,
    RemoveInventoryTool,
    UpdateQuantityTool,
)


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def _item(service: InventoryService, name: str = "ESP32", **kwargs):  # type: ignore[no-untyped-def]
    return await service.add_item(InventoryItemCreate(name=name, **kwargs))


async def test_add_item_persists_and_audits(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service, quantity=10, unit="pcs", min_quantity=3)

    assert item.name == "ESP32"
    assert item.quantity == 10
    assert "inventory.add_item" in await _audit_actions(db_session)


async def test_adjust_quantity_up_and_down(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service, quantity=10)

    assert (await service.adjust_quantity(item.id, -4)).quantity == 6
    assert (await service.adjust_quantity(item.id, 2)).quantity == 8
    assert "inventory.adjust_quantity" in await _audit_actions(db_session)


async def test_adjust_quantity_cannot_go_negative(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service, quantity=2)

    with pytest.raises(InventoryError, match="negative"):
        await service.adjust_quantity(item.id, -5)

    # The failed adjustment must not have changed anything.
    assert (await service.get_item(item.id)).quantity == 2


async def test_consume_and_restock(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service, quantity=10, unit="pcs")

    assert (await service.consume_item(item.id, 3)).quantity == 7
    assert (await service.restock_item(item.id, 5)).quantity == 12

    with pytest.raises(InventoryError, match="insufficient stock"):
        await service.consume_item(item.id, 99)
    with pytest.raises(InventoryError):
        await service.consume_item(item.id, 0)
    with pytest.raises(InventoryError):
        await service.restock_item(item.id, -1)


async def test_set_quantity_and_update_fields(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service, quantity=10)

    assert (await service.set_quantity(item.id, 42)).quantity == 42
    with pytest.raises(InventoryError):
        await service.set_quantity(item.id, -1)

    updated = await service.update_item(
        item.id, InventoryItemUpdate(location="drawer A", min_quantity=5)
    )
    assert updated.location == "drawer A"
    assert updated.min_quantity == 5

    with pytest.raises(InventoryError):
        await service.update_item(item.id, InventoryItemUpdate())


async def test_low_stock_detection(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    await _item(service, name="OLED", quantity=2, min_quantity=5)
    await _item(service, name="USB cable", quantity=5, min_quantity=5)
    await _item(service, name="resistor", quantity=500, min_quantity=10)

    low = await service.low_stock_items()
    assert [i.name for i in low] == ["OLED", "USB cable"]


async def test_delete_item(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    item = await _item(service)

    result = await service.delete_item(item.id)
    assert result["name"] == "ESP32"
    assert await service.list_items() == []
    assert "inventory.delete_item" in await _audit_actions(db_session)

    with pytest.raises(InventoryError, match="not found"):
        await service.delete_item(item.id)


async def test_list_items_filters_by_category(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    await _item(service, name="ESP32", category="electronics")
    await _item(service, name="battery", category="consumable")

    electronics = await service.list_items(category="electronics")
    assert [i.name for i in electronics] == ["ESP32"]


# ---- Agent tools ----
async def test_add_inventory_tool_requires_approval(
    db_session: AsyncSession,
) -> None:
    tool = AddInventoryTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run({"name": "ESP32"}, granted=PermissionLevel.EXECUTE, approved=False)


async def test_inventory_tools_flow(db_session: AsyncSession) -> None:
    added = await AddInventoryTool(db_session).run(
        {"name": "ESP32", "quantity": 5, "min_quantity": 2, "category": "electronics"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    item_id = added["id"]
    assert added["low_stock"] is False

    removed = await RemoveInventoryTool(db_session).run(
        {"item_id": item_id, "quantity": 4},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert removed["quantity"] == 1
    assert removed["low_stock"] is True

    absolute = await UpdateQuantityTool(db_session).run(
        {"item_id": item_id, "quantity": 10},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert absolute["quantity"] == 10

    listed = await ListInventoryTool(db_session).run({}, granted=PermissionLevel.READ)
    assert listed["count"] == 1

    # Consuming more than available surfaces as a domain error, not silent success.
    with pytest.raises(InventoryError, match="insufficient stock"):
        await RemoveInventoryTool(db_session).run(
            {"item_id": item_id, "quantity": 99},
            granted=PermissionLevel.EXECUTE,
            approved=True,
        )


async def test_low_stock_tool_is_a_read(db_session: AsyncSession) -> None:
    service = InventoryService(db_session)
    await _item(service, name="OLED", quantity=1, min_quantity=5)

    result = await LowStockItemsTool(db_session).run({}, granted=PermissionLevel.READ)
    assert result["count"] == 1
    assert result["items"][0]["low_stock"] is True


# ---- HTTP ----
async def test_inventory_http_flow(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/inventory",
        json={"name": "ESP32", "quantity": 5, "min_quantity": 2, "unit": "pcs"},
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    adjusted = await client.post(
        f"/api/v1/inventory/{item_id}/adjust", json={"delta": -2}
    )
    assert adjusted.json()["quantity"] == 3

    consumed = await client.post(
        f"/api/v1/inventory/{item_id}/consume", json={"quantity": 2}
    )
    assert consumed.json()["quantity"] == 1

    restocked = await client.post(
        f"/api/v1/inventory/{item_id}/restock", json={"quantity": 9}
    )
    assert restocked.json()["quantity"] == 10

    absolute = await client.put(
        f"/api/v1/inventory/{item_id}/quantity", json={"quantity": 1}
    )
    assert absolute.json()["quantity"] == 1

    # min_quantity was 2, so 1 unit on hand is low stock.
    low = await client.get("/api/v1/inventory/low-stock")
    assert [i["name"] for i in low.json()] == ["ESP32"]

    assert (await client.delete(f"/api/v1/inventory/{item_id}")).status_code == 204
    assert (await client.get(f"/api/v1/inventory/{item_id}")).status_code == 404


async def test_inventory_http_error_paths(client: AsyncClient) -> None:
    item_id = (
        await client.post("/api/v1/inventory", json={"name": "battery", "quantity": 1})
    ).json()["id"]

    too_much = await client.post(
        f"/api/v1/inventory/{item_id}/consume", json={"quantity": 10}
    )
    assert too_much.status_code == 400
    assert "insufficient stock" in too_much.json()["detail"]

    negative = await client.post(
        f"/api/v1/inventory/{item_id}/adjust", json={"delta": -99}
    )
    assert negative.status_code == 400

    assert (
        await client.post("/api/v1/inventory", json={"name": "x", "quantity": -1})
    ).status_code == 422
    assert (
        await client.get("/api/v1/inventory/00000000-0000-0000-0000-000000000000")
    ).status_code == 404
