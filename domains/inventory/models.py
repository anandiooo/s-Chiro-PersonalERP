"""Inventory ORM models (Phase 2).

Tracks household items, electronics components and consumables (ESP32, OLED,
USB cables, batteries, resistors...).

Quantities are integers and can never go negative -- enforced by a database
check constraint as well as by the service (spec 18: never rely on
application-level validation alone).

Spec reference: sections 7.6, 18.
"""

from __future__ import annotations

from core.db_base import BaseModel
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class InventoryItem(BaseModel):
    """A countable stock item."""

    __tablename__ = "inventory_items"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    unit: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pcs", server_default="pcs"
    )
    # At or below this quantity the item is reported as low stock.
    min_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_inventory_items_quantity_non_negative"),
        CheckConstraint(
            "min_quantity >= 0", name="ck_inventory_items_min_quantity_non_negative"
        ),
        Index("ix_inventory_items_name", "name"),
        Index("ix_inventory_items_category", "category"),
    )
