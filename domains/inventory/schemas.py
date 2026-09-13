"""Inventory Pydantic schemas (Phase 2).

Spec reference: sections 7.6, 17.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from core.schemas import BaseSchema
from pydantic import Field

MAX_QUANTITY = 1_000_000


class InventoryItemCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    quantity: int = Field(default=0, ge=0, le=MAX_QUANTITY)
    unit: str = Field(default="pcs", min_length=1, max_length=24)
    min_quantity: int = Field(default=0, ge=0, le=MAX_QUANTITY)
    location: str | None = Field(default=None, max_length=120)
    notes: str | None = None


class InventoryItemUpdate(BaseSchema):
    """Partial update -- only the supplied fields are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, min_length=1, max_length=24)
    min_quantity: int | None = Field(default=None, ge=0, le=MAX_QUANTITY)
    location: str | None = Field(default=None, max_length=120)
    notes: str | None = None


class QuantityDelta(BaseSchema):
    """Signed adjustment for ``POST /inventory/{id}/adjust``."""

    delta: int = Field(ge=-MAX_QUANTITY, le=MAX_QUANTITY)


class QuantityAmount(BaseSchema):
    """Positive amount for consume/restock endpoints."""

    quantity: int = Field(gt=0, le=MAX_QUANTITY)


class SetQuantity(BaseSchema):
    """Absolute quantity for the ``inventory.update_quantity`` tool."""

    quantity: int = Field(ge=0, le=MAX_QUANTITY)


class InventoryItemRead(BaseSchema):
    id: uuid.UUID
    name: str
    category: str | None
    quantity: int
    unit: str
    min_quantity: int
    location: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
