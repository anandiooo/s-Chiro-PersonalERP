"""Asset Pydantic schemas (Phase 2).

Spec reference: sections 7.5, 17.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from datetime import datetime
from decimal import Decimal

from core.schemas import BaseSchema
from pydantic import Field

from domains.assets.models import AssetCategory, AssetCondition

NonNegativeMoney = Field(default=None, ge=0, max_digits=18, decimal_places=2)


class AssetCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    category: AssetCategory = AssetCategory.OTHER
    purchase_date: date_type | None = None
    purchase_price: Decimal | None = NonNegativeMoney
    current_value: Decimal | None = NonNegativeMoney
    condition: AssetCondition = AssetCondition.GOOD
    serial_number: str | None = Field(default=None, max_length=120)
    warranty_until: date_type | None = None
    notes: str | None = None


class AssetUpdate(BaseSchema):
    """Partial update -- only the supplied fields are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: AssetCategory | None = None
    purchase_date: date_type | None = None
    purchase_price: Decimal | None = NonNegativeMoney
    current_value: Decimal | None = NonNegativeMoney
    condition: AssetCondition | None = None
    serial_number: str | None = Field(default=None, max_length=120)
    warranty_until: date_type | None = None
    notes: str | None = None


class AssetRead(BaseSchema):
    id: uuid.UUID
    name: str
    category: AssetCategory
    purchase_date: date_type | None
    purchase_price: Decimal | None
    current_value: Decimal | None
    condition: AssetCondition
    serial_number: str | None
    warranty_until: date_type | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class AssetSummary(BaseSchema):
    """Deterministic roll-up computed in SQL (spec 9)."""

    total_assets: int
    total_purchase_price: Decimal
    total_current_value: Decimal
    total_depreciation: Decimal
    by_category: dict[str, int]
