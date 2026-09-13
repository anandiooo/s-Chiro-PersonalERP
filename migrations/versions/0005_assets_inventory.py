"""create assets and inventory_items tables

Revision ID: 0005_assets_inventory
Revises: 0004_education
Create Date: 2026-09-13

Hand-written to match domains/assets/models.py and domains/inventory/models.py.
Asset values are NUMERIC(18, 2); inventory quantities are integers that can
never go negative (enforced by a check constraint as well as the service).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005_assets_inventory"
down_revision: str | None = "0004_education"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


asset_category = postgresql.ENUM(
    "electronics",
    "furniture",
    "vehicle",
    "appliance",
    "tool",
    "other",
    name="asset_category",
)
asset_condition = postgresql.ENUM(
    "new", "good", "fair", "poor", "broken", name="asset_condition"
)

def _timestamps() -> tuple[sa.Column, ...]:
    """Fresh ``created_at``/``updated_at`` columns for each table.

    Column objects are stateful, so they cannot be shared between
    ``op.create_table`` calls.
    """
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def upgrade() -> None:
    bind = op.get_bind()
    asset_category.create(bind, checkfirst=True)
    asset_condition.create(bind, checkfirst=True)

    op.create_table(
        "assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "category",
            postgresql.ENUM(name="asset_category", create_type=False),
            nullable=False,
        ),
        sa.Column("purchase_date", sa.Date(), nullable=True),
        sa.Column("purchase_price", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("current_value", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column(
            "condition",
            postgresql.ENUM(name="asset_condition", create_type=False),
            nullable=False,
        ),
        sa.Column("serial_number", sa.String(length=120), nullable=True),
        sa.Column("warranty_until", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("extra_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "(purchase_price IS NULL OR purchase_price >= 0)"
            " AND (current_value IS NULL OR current_value >= 0)",
            name="ck_assets_values_non_negative",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assets_category", "assets", ["category"])
    op.create_index("ix_assets_condition", "assets", ["condition"])
    op.create_index("ix_assets_purchase_date", "assets", ["purchase_date"])

    op.create_table(
        "inventory_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=True),
        sa.Column("quantity", sa.Integer(), server_default="0", nullable=False),
        sa.Column("unit", sa.String(length=24), server_default="pcs", nullable=False),
        sa.Column("min_quantity", sa.Integer(), server_default="0", nullable=False),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("extra_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "quantity >= 0", name="ck_inventory_items_quantity_non_negative"
        ),
        sa.CheckConstraint(
            "min_quantity >= 0", name="ck_inventory_items_min_quantity_non_negative"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_inventory_items_name", "inventory_items", ["name"])
    op.create_index("ix_inventory_items_category", "inventory_items", ["category"])


def downgrade() -> None:
    op.drop_index("ix_inventory_items_category", table_name="inventory_items")
    op.drop_index("ix_inventory_items_name", table_name="inventory_items")
    op.drop_table("inventory_items")

    op.drop_index("ix_assets_purchase_date", table_name="assets")
    op.drop_index("ix_assets_condition", table_name="assets")
    op.drop_index("ix_assets_category", table_name="assets")
    op.drop_table("assets")

    bind = op.get_bind()
    asset_condition.drop(bind, checkfirst=True)
    asset_category.drop(bind, checkfirst=True)
