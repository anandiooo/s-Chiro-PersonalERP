"""Tests for the Assets domain (service + tools + HTTP)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from core.audit import AuditLog
from domains.assets.models import AssetCategory, AssetCondition
from domains.assets.schemas import AssetCreate, AssetUpdate
from domains.assets.service import AssetError, AssetService
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.assets.tools import (
    AddAssetTool,
    DeleteAssetTool,
    ListAssetsTool,
    UpdateAssetTool,
)


async def _audit_actions(session: AsyncSession) -> list[str]:
    result = await session.execute(select(AuditLog.action))
    return list(result.scalars().all())


async def test_create_asset_persists_and_audits(db_session: AsyncSession) -> None:
    service = AssetService(db_session)
    asset = await service.create_asset(
        AssetCreate(
            name="ThinkPad X1",
            category=AssetCategory.ELECTRONICS,
            purchase_price=Decimal("15000000"),
            current_value=Decimal("12000000"),
            purchase_date=date(2025, 1, 15),
        )
    )

    assert asset.name == "ThinkPad X1"
    assert asset.category is AssetCategory.ELECTRONICS
    assert asset.purchase_price == Decimal("15000000.00")
    assert "assets.create_asset" in await _audit_actions(db_session)


async def test_list_assets_filters_by_category(db_session: AsyncSession) -> None:
    service = AssetService(db_session)
    await service.create_asset(
        AssetCreate(name="laptop", category=AssetCategory.ELECTRONICS)
    )
    await service.create_asset(
        AssetCreate(name="desk", category=AssetCategory.FURNITURE)
    )

    assert [a.name for a in await service.list_assets()] == ["desk", "laptop"]
    electronics = await service.list_assets(category=AssetCategory.ELECTRONICS)
    assert [a.name for a in electronics] == ["laptop"]


async def test_update_asset_changes_fields(db_session: AsyncSession) -> None:
    service = AssetService(db_session)
    asset = await service.create_asset(AssetCreate(name="camera"))

    updated = await service.update_asset(
        asset.id,
        AssetUpdate(
            condition=AssetCondition.FAIR, current_value=Decimal("2000000")
        ),
    )
    assert updated.condition is AssetCondition.FAIR
    assert updated.current_value == Decimal("2000000.00")
    assert "assets.update_asset" in await _audit_actions(db_session)

    with pytest.raises(AssetError):
        await service.update_asset(asset.id, AssetUpdate())


async def test_delete_asset_removes_row(db_session: AsyncSession) -> None:
    service = AssetService(db_session)
    asset = await service.create_asset(AssetCreate(name="old phone"))

    result = await service.delete_asset(asset.id)
    assert result["name"] == "old phone"
    assert await service.list_assets() == []
    assert "assets.delete_asset" in await _audit_actions(db_session)

    with pytest.raises(AssetError, match="not found"):
        await service.delete_asset(asset.id)


async def test_asset_summary_aggregates(db_session: AsyncSession) -> None:
    service = AssetService(db_session)
    await service.create_asset(
        AssetCreate(
            name="laptop",
            category=AssetCategory.ELECTRONICS,
            purchase_price=Decimal("10000000"),
            current_value=Decimal("7000000"),
        )
    )
    await service.create_asset(
        AssetCreate(
            name="desk",
            category=AssetCategory.FURNITURE,
            purchase_price=Decimal("2000000"),
            current_value=Decimal("1500000"),
        )
    )
    # No monetary values at all -> contributes counts only.
    await service.create_asset(AssetCreate(name="mystery box"))

    summary = await service.get_summary()
    assert summary.total_assets == 3
    assert summary.total_purchase_price == Decimal("12000000.00")
    assert summary.total_current_value == Decimal("8500000.00")
    assert summary.total_depreciation == Decimal("3500000.00")
    assert summary.by_category == {"electronics": 1, "furniture": 1, "other": 1}


async def test_unknown_asset_raises(db_session: AsyncSession) -> None:
    import uuid

    service = AssetService(db_session)
    with pytest.raises(AssetError, match="not found"):
        await service.get_asset(uuid.uuid4())


# ---- Agent tools ----
async def test_add_asset_tool_requires_approval(db_session: AsyncSession) -> None:
    tool = AddAssetTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run({"name": "laptop"}, granted=PermissionLevel.EXECUTE, approved=False)


async def test_add_and_list_asset_tools(db_session: AsyncSession) -> None:
    tool = AddAssetTool(db_session)
    result = await tool.run(
        {
            "name": "ThinkPad",
            "category": "electronics",
            "purchase_price": "15000000",
            "purchase_date": "2025-01-15",
        },
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True
    assert result["category"] == "electronics"
    assert result["purchase_price"] == "15000000.00"

    listed = await ListAssetsTool(db_session).run({}, granted=PermissionLevel.READ)
    assert listed["count"] == 1
    assert set(listed["assets"][0]) == {
        "id",
        "name",
        "category",
        "condition",
        "purchase_date",
        "purchase_price",
        "current_value",
        "warranty_until",
    }


async def test_update_asset_tool_requires_execute(db_session: AsyncSession) -> None:
    asset = await AssetService(db_session).create_asset(AssetCreate(name="camera"))
    tool = UpdateAssetTool(db_session)

    with pytest.raises(PermissionDenied):
        await tool.run(
            {"asset_id": str(asset.id), "condition": "broken"},
            granted=PermissionLevel.READ,
            approved=True,
        )

    updated = await tool.run(
        {"asset_id": str(asset.id), "condition": "broken"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert updated["condition"] == "broken"


async def test_delete_asset_tool_requires_highest_permission(
    db_session: AsyncSession,
) -> None:
    asset = await AssetService(db_session).create_asset(AssetCreate(name="old phone"))
    tool = DeleteAssetTool(db_session)

    with pytest.raises(PermissionDenied):
        await tool.run(
            {"asset_id": str(asset.id)}, granted=PermissionLevel.EXECUTE, approved=True
        )
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"asset_id": str(asset.id)}, granted=PermissionLevel.AUTONOMOUS, approved=False
        )

    assert (
        await tool.run(
            {"asset_id": str(asset.id)},
            granted=PermissionLevel.AUTONOMOUS,
            approved=True,
        )
    )["success"] is True


# ---- HTTP ----
async def test_asset_http_flow(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/assets",
        json={
            "name": "ThinkPad",
            "category": "electronics",
            "purchase_price": "15000000",
            "current_value": "12000000",
            "warranty_until": (date.today() + timedelta(days=365)).isoformat(),
        },
    )
    assert created.status_code == 201
    asset_id = created.json()["id"]

    summary = await client.get("/api/v1/assets/summary")
    assert summary.status_code == 200
    assert summary.json()["total_depreciation"] == "3000000.00"

    patched = await client.patch(
        f"/api/v1/assets/{asset_id}", json={"condition": "fair"}
    )
    assert patched.status_code == 200
    assert patched.json()["condition"] == "fair"

    assert (
        await client.get("/api/v1/assets", params={"category": "furniture"})
    ).json() == []
    assert len((await client.get("/api/v1/assets")).json()) == 1

    assert (await client.delete(f"/api/v1/assets/{asset_id}")).status_code == 204
    assert (await client.get(f"/api/v1/assets/{asset_id}")).status_code == 404


async def test_asset_http_validation_errors(client: AsyncClient) -> None:
    assert (
        await client.post("/api/v1/assets", json={"name": "", "category": "electronics"})
    ).status_code == 422
    assert (
        await client.post(
            "/api/v1/assets", json={"name": "x", "purchase_price": "-5"}
        )
    ).status_code == 422
