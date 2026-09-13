"""Asset agent tools (Phase 2).

Concrete ``Tool`` subclasses that call ``AssetService`` -- never repositories or
SQL (spec RULES 2, 6). Deletion is destructive and mapped to ``AUTONOMOUS``.

Spec reference: sections 7.5, 12, 13.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from decimal import Decimal
from typing import Any

from domains.assets.models import AssetCategory, AssetCondition
from domains.assets.schemas import AssetCreate, AssetUpdate
from domains.assets.service import AssetService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool
from agent.tools.serializers import asset_dict


class AddAssetArgs(BaseModel):
    """Input schema for assets.add_asset."""

    name: str = Field(min_length=1, max_length=160)
    category: AssetCategory = AssetCategory.OTHER
    purchase_date: date_type | None = None
    purchase_price: Decimal | None = Field(default=None, ge=0)
    current_value: Decimal | None = Field(default=None, ge=0)
    condition: AssetCondition = AssetCondition.GOOD
    serial_number: str | None = Field(default=None, max_length=120)
    warranty_until: date_type | None = None


class AddAssetTool(Tool[AddAssetArgs]):
    name = "assets.add_asset"
    description = "Register a new asset (laptop, camera, furniture...) with its value."
    input_model = AddAssetArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = AssetService(session, source=source)

    async def _run(self, args: AddAssetArgs) -> dict[str, Any]:
        asset = await self._service.create_asset(
            AssetCreate(
                name=args.name,
                category=args.category,
                purchase_date=args.purchase_date,
                purchase_price=args.purchase_price,
                current_value=args.current_value,
                condition=args.condition,
                serial_number=args.serial_number,
                warranty_until=args.warranty_until,
            )
        )
        return {"success": True, **asset_dict(asset)}


class ListAssetsArgs(BaseModel):
    """Input schema for assets.list_assets."""

    category: AssetCategory | None = None
    limit: int = Field(default=20, ge=1, le=100)


class ListAssetsTool(Tool[ListAssetsArgs]):
    name = "assets.list_assets"
    description = "List owned assets, optionally filtered by category."
    input_model = ListAssetsArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = AssetService(session, source=source)

    async def _run(self, args: ListAssetsArgs) -> dict[str, Any]:
        assets = await self._service.list_assets(category=args.category, limit=args.limit)
        return {
            "success": True,
            "count": len(assets),
            "assets": [asset_dict(a) for a in assets],
        }


class GetAssetArgs(BaseModel):
    """Input schema for assets.get_asset."""

    asset_id: uuid.UUID


class GetAssetTool(Tool[GetAssetArgs]):
    name = "assets.get_asset"
    description = "Fetch one asset by id, including warranty and value."
    input_model = GetAssetArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = AssetService(session, source=source)

    async def _run(self, args: GetAssetArgs) -> dict[str, Any]:
        asset = await self._service.get_asset(args.asset_id)
        return {
            "success": True,
            **asset_dict(asset),
            "notes": asset.notes,
            "serial_number": asset.serial_number,
        }


class UpdateAssetArgs(BaseModel):
    """Input schema for assets.update_asset (partial update)."""

    asset_id: uuid.UUID
    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: AssetCategory | None = None
    condition: AssetCondition | None = None
    current_value: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class UpdateAssetTool(Tool[UpdateAssetArgs]):
    name = "assets.update_asset"
    description = "Update an asset's name, category, condition, current value or notes."
    input_model = UpdateAssetArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = AssetService(session, source=source)

    async def _run(self, args: UpdateAssetArgs) -> dict[str, Any]:
        asset = await self._service.update_asset(
            args.asset_id,
            AssetUpdate(
                name=args.name,
                category=args.category,
                condition=args.condition,
                current_value=args.current_value,
                notes=args.notes,
            ),
        )
        return {"success": True, **asset_dict(asset)}


class DeleteAssetArgs(BaseModel):
    """Input schema for assets.delete_asset."""

    asset_id: uuid.UUID


class DeleteAssetTool(Tool[DeleteAssetArgs]):
    name = "assets.delete_asset"
    description = (
        "Permanently delete an asset. Destructive and irreversible -- requires "
        "explicit user confirmation and the highest permission level."
    )
    input_model = DeleteAssetArgs
    permission_level = PermissionLevel.AUTONOMOUS

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = AssetService(session, source=source)

    async def _run(self, args: DeleteAssetArgs) -> dict[str, Any]:
        result = await self._service.delete_asset(args.asset_id)
        return {"success": True, **result}
