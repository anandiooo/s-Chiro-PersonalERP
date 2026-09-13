"""Asset service -- business logic (Phase 2).

Same contract as the finance/tasks slices: rules live here, every write is
audited (spec 14) and verified by re-reading the persisted row before success is
reported (spec 15).

Spec reference: sections 7.5, 9, 14, 15.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from core.audit import write_audit
from sqlalchemy.ext.asyncio import AsyncSession

from domains.assets.models import Asset, AssetCategory
from domains.assets.repository import AssetRepository
from domains.assets.schemas import AssetCreate, AssetSummary, AssetUpdate

_CENTS = Decimal("0.01")
_ZERO = Decimal("0.00")

_ASSET_FIELDS = (
    "name",
    "category",
    "purchase_date",
    "purchase_price",
    "current_value",
    "condition",
    "serial_number",
    "warranty_until",
    "notes",
)


def _norm(value: Any) -> Any:
    """Normalize a value for comparison (enums -> their stored value)."""
    return value.value if hasattr(value, "value") else value


def _money(value: Decimal | None) -> Decimal | None:
    return None if value is None else Decimal(value).quantize(_CENTS)


class AssetError(Exception):
    """Domain error for invalid asset operations."""


class AssetService:
    """Coordinates the asset repository, audit and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.assets = AssetRepository(session)

    # ---- Reads ----
    async def get_asset(self, asset_id: uuid.UUID) -> Asset:
        asset = await self.assets.get(asset_id)
        if asset is None:
            raise AssetError(f"asset not found: {asset_id}")
        return asset

    async def list_assets(
        self, *, category: AssetCategory | None = None, limit: int = 100, offset: int = 0
    ) -> list[Asset]:
        return await self.assets.list_filtered(
            category=category, limit=limit, offset=offset
        )

    async def get_summary(self) -> AssetSummary:
        """Deterministic roll-up: totals come from SQL, not the LLM (spec 9)."""
        count, purchase, current = await self.assets.totals()
        purchase = purchase or _ZERO
        current = current or _ZERO
        return AssetSummary(
            total_assets=count,
            total_purchase_price=_money(purchase) or _ZERO,
            total_current_value=_money(current) or _ZERO,
            total_depreciation=_money(purchase - current) or _ZERO,
            by_category=await self.assets.count_by_category(),
        )

    # ---- Writes ----
    async def create_asset(self, data: AssetCreate) -> Asset:
        asset = Asset(
            name=data.name,
            category=data.category,
            purchase_date=data.purchase_date,
            purchase_price=_money(data.purchase_price),
            current_value=_money(data.current_value),
            condition=data.condition,
            serial_number=data.serial_number,
            warranty_until=data.warranty_until,
            notes=data.notes,
            extra_data={},
        )
        await self.assets.add(asset)
        return await self._verify_and_audit(
            asset,
            action="assets.create_asset",
            arguments=data.model_dump(mode="json"),
            expected={
                "name": data.name,
                "category": data.category,
                "condition": data.condition,
                "purchase_price": _money(data.purchase_price),
            },
            changed={"name": data.name, "category": _norm(data.category)},
        )

    async def update_asset(self, asset_id: uuid.UUID, data: AssetUpdate) -> Asset:
        """Apply a partial update.

        Note: an explicit ``None`` means "not supplied", so nullable fields
        cannot be cleared here.
        """
        asset = await self.get_asset(asset_id)
        changed = self._apply_update(asset, data)
        if not changed:
            raise AssetError("no updatable fields supplied")
        await self.session.flush()
        return await self._verify_and_audit(
            asset,
            action="assets.update_asset",
            arguments={"asset_id": str(asset_id), **data.model_dump(mode="json")},
            expected={field: getattr(asset, field) for field in changed},
            changed=changed,
        )

    async def delete_asset(self, asset_id: uuid.UUID) -> dict[str, str]:
        """Hard-delete an asset. Destructive -> high-risk permission at tool level."""
        asset = await self.get_asset(asset_id)
        name = asset.name
        await self.session.delete(asset)
        await self.session.flush()
        if await self.assets.exists(asset_id):
            await write_audit(
                self.session,
                action="assets.delete_asset",
                source=self.source,
                entity_type="asset",
                entity_id=asset_id,
                arguments={"asset_id": str(asset_id)},
                result={"error": "verification_failed"},
                success=False,
            )
            raise AssetError("asset deletion verification failed: row still present")
        await write_audit(
            self.session,
            action="assets.delete_asset",
            source=self.source,
            entity_type="asset",
            entity_id=asset_id,
            arguments={"asset_id": str(asset_id)},
            result={"deleted": True, "name": name},
        )
        return {"asset_id": str(asset_id), "name": name}

    # ---- Internals ----
    def _apply_update(self, asset: Asset, data: AssetUpdate) -> dict[str, object]:
        """Apply supplied fields, returning a compact change summary."""
        changed: dict[str, object] = {}
        for field in _ASSET_FIELDS:
            value = getattr(data, field)
            if value is None or getattr(asset, field) == value:
                continue
            if field in {"purchase_price", "current_value"}:
                value = _money(value)
            setattr(asset, field, value)
            changed[field] = _norm(value)
        return changed

    async def _verify_and_audit(
        self,
        asset: Asset,
        *,
        action: str,
        arguments: dict[str, Any],
        expected: dict[str, Any],
        changed: dict[str, Any],
    ) -> Asset:
        """Re-read the row from the DB, compare to intent, then audit (spec 15)."""
        await self.session.refresh(asset)
        actual = {field: _norm(getattr(asset, field)) for field in expected}
        wanted = {field: _norm(value) for field, value in expected.items()}
        if actual != wanted:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="asset",
                entity_id=asset.id,
                arguments=arguments,
                result={
                    "error": "verification_failed",
                    "expected": {k: str(v) for k, v in wanted.items()},
                    "actual": {k: str(v) for k, v in actual.items()},
                },
                success=False,
            )
            raise AssetError(
                f"asset verification failed after write: expected {wanted}, found {actual}"
            )
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="asset",
            entity_id=asset.id,
            arguments=arguments,
            result={
                "asset_id": str(asset.id),
                "changed": changed,
                "category": asset.category.value,
            },
        )
        return asset
