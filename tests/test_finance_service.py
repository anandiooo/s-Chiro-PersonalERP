"""Unit tests for FinanceService business logic."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from domains.finance.models import Account, AuditLog
from domains.finance.schemas import ExpenseCreate, IncomeCreate, TransferCreate
from domains.finance.service import FinanceError, FinanceService
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _account(service: FinanceService, name: str = "Cash") -> Account:
    return await service.create_account(name=name, type="cash", currency="IDR")


async def test_create_expense_persists_and_audits(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    acct = await _account(service)

    txn = await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("35000"), category="food")
    )

    assert txn.amount == Decimal("35000.00")
    assert txn.category == "food"

    # Audit entry recorded for the create_expense action.
    count = await db_session.execute(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "finance.create_expense"
        )
    )
    assert count.scalar_one() == 1


async def test_balance_reflects_income_and_expense(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    acct = await _account(service)

    await service.create_income(
        IncomeCreate(account_id=acct.id, amount=Decimal("100000"), category="salary")
    )
    await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("30000"), category="food")
    )

    balance = await service.get_balance(acct.id)
    assert balance == Decimal("70000.00")


async def test_transfer_is_not_income(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    src = await _account(service, "Bank")
    dst = await _account(service, "Wallet")

    await service.create_income(
        IncomeCreate(account_id=src.id, amount=Decimal("100000"))
    )
    await service.create_transfer(
        TransferCreate(
            from_account_id=src.id, to_account_id=dst.id, amount=Decimal("40000")
        )
    )

    # Transfer moves money: src down, dst up; totals unchanged.
    assert await service.get_balance(src.id) == Decimal("60000.00")
    assert await service.get_balance(dst.id) == Decimal("40000.00")

    # A transfer must NOT count as income in the monthly summary.
    today = date.today()
    summary = await service.get_monthly_summary(year=today.year, month=today.month)
    assert summary.total_income == Decimal("100000.00")
    assert summary.total_expense == Decimal("0.00")


async def test_monthly_summary_by_category(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    acct = await _account(service)
    await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("35000"), category="food")
    )
    await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("15000"), category="food")
    )
    await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("20000"), category="transport")
    )

    today = date.today()
    summary = await service.get_monthly_summary(year=today.year, month=today.month)
    assert summary.total_expense == Decimal("70000.00")
    by_cat = {c.category: c.total for c in summary.by_category}
    assert by_cat["food"] == Decimal("50000.00")
    assert by_cat["transport"] == Decimal("20000.00")


async def test_transfer_same_account_rejected(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    acct = await _account(service)
    with pytest.raises(FinanceError):
        await service.create_transfer(
            TransferCreate(
                from_account_id=acct.id, to_account_id=acct.id, amount=Decimal("1000")
            )
        )


async def test_expense_unknown_account_rejected(db_session: AsyncSession) -> None:
    import uuid

    service = FinanceService(db_session)
    with pytest.raises(FinanceError):
        await service.create_expense(
            ExpenseCreate(account_id=uuid.uuid4(), amount=Decimal("1000"))
        )
