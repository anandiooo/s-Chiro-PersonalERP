"""Asset ORM models (Phase 2).

Tracks personal property (laptop, camera, phone, electronics, furniture,
vehicles...). Values are ``Numeric(18, 2)``/``Decimal`` -- never float.

Spec 7.5 explicitly warns against storing unnecessary sensitive data, so
``serial_number`` is the only identifying field kept and it is optional.

Spec reference: sections 7.5, 18.
"""

from __future__ import annotations

import enum
from datetime import date
from decimal import Decimal

from core.db_base import BaseModel, enum_values
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    Enum,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

# JSONB on PostgreSQL, generic JSON elsewhere (e.g. SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class AssetCategory(enum.StrEnum):
    """Broad class of asset."""

    ELECTRONICS = "electronics"
    FURNITURE = "furniture"
    VEHICLE = "vehicle"
    APPLIANCE = "appliance"
    TOOL = "tool"
    OTHER = "other"


class AssetCondition(enum.StrEnum):
    """Physical condition of an asset."""

    NEW = "new"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    BROKEN = "broken"


class Asset(BaseModel):
    """A single owned asset."""

    __tablename__ = "assets"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[AssetCategory] = mapped_column(
        Enum(AssetCategory, name="asset_category", values_callable=enum_values),
        nullable=False,
        default=AssetCategory.OTHER,
    )
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    current_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    condition: Mapped[AssetCondition] = mapped_column(
        Enum(AssetCondition, name="asset_condition", values_callable=enum_values),
        nullable=False,
        default=AssetCondition.GOOD,
    )
    serial_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    warranty_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra_data: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    __table_args__ = (
        CheckConstraint(
            "(purchase_price IS NULL OR purchase_price >= 0)"
            " AND (current_value IS NULL OR current_value >= 0)",
            name="ck_assets_values_non_negative",
        ),
        Index("ix_assets_category", "category"),
        Index("ix_assets_condition", "condition"),
        Index("ix_assets_purchase_date", "purchase_date"),
    )
