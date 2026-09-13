"""Finance Pydantic schemas (Phase 1).

Monetary values use ``Decimal`` with a positive-magnitude constraint. Schemas
are the API/tool contract; ORM models stay internal.

Spec reference: sections 7.1, 17.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from decimal import Decimal

from core.schemas import BaseSchema
from pydantic import Field

from domains.finance.models import AccountType, TransactionType

PositiveAmount = Field(gt=0, max_digits=18, decimal_places=2)


# ---- Accounts ----
class AccountCreate(BaseSchema):
    name: str = Field(min_length=1, max_length=120)
    type: AccountType = AccountType.CASH
    currency: str = Field(default="IDR", min_length=3, max_length=3)


class AccountRead(BaseSchema):
    id: uuid.UUID
    name: str
    type: AccountType
    currency: str
    active: bool


# ---- Transactions ----
class ExpenseCreate(BaseSchema):
    account_id: uuid.UUID
    amount: Decimal = PositiveAmount
    category: str | None = Field(default=None, max_length=80)
    description: str | None = None
    date: date_type | None = None


class IncomeCreate(BaseSchema):
    account_id: uuid.UUID
    amount: Decimal = PositiveAmount
    category: str | None = Field(default=None, max_length=80)
    description: str | None = None
    date: date_type | None = None


class TransferCreate(BaseSchema):
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    amount: Decimal = PositiveAmount
    description: str | None = None
    date: date_type | None = None


class TransactionRead(BaseSchema):
    id: uuid.UUID
    date: date_type
    description: str | None
    category: str | None
    amount: Decimal
    transaction_type: TransactionType
    account_id: uuid.UUID
    counterparty_account_id: uuid.UUID | None


# ---- Summaries ----
class CategoryTotal(BaseSchema):
    category: str | None
    total: Decimal


class MonthlySummary(BaseSchema):
    year: int
    month: int
    total_income: Decimal
    total_expense: Decimal
    net: Decimal
    by_category: list[CategoryTotal]


class SpendingAnomaly(BaseSchema):
    """A category that spent unusually much (deterministic detection, spec 24)."""

    category: str | None
    current_total: Decimal
    baseline_average: Decimal
    ratio: Decimal | None
    threshold: Decimal
