"""Tests for finance agent tools: schema validation + permission enforcement."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from domains.finance.service import FinanceService
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.base import ToolError
from agent.tools.finance.tools import CreateExpenseTool, GetMonthlySummaryTool


async def _account_id(db_session: AsyncSession) -> uuid.UUID:
    service = FinanceService(db_session)
    acct = await service.create_account(name="Cash")
    return acct.id


async def test_create_expense_tool_blocked_without_approval(
    db_session: AsyncSession,
) -> None:
    account_id = await _account_id(db_session)
    tool = CreateExpenseTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"account_id": str(account_id), "amount": 35000, "category": "food"},
            granted=PermissionLevel.EXECUTE,
            approved=False,
        )


async def test_create_expense_tool_succeeds_with_approval(
    db_session: AsyncSession,
) -> None:
    account_id = await _account_id(db_session)
    tool = CreateExpenseTool(db_session)
    result = await tool.run(
        {"account_id": str(account_id), "amount": 35000, "category": "food"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True
    assert result["amount"] == "35000.00"
    assert result["category"] == "food"


async def test_create_expense_tool_denied_when_only_read_granted(
    db_session: AsyncSession,
) -> None:
    account_id = await _account_id(db_session)
    tool = CreateExpenseTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"account_id": str(account_id), "amount": 100},
            granted=PermissionLevel.READ,
            approved=True,
        )


async def test_summary_tool_read_only_runs(db_session: AsyncSession) -> None:
    # Seed one expense.
    service = FinanceService(db_session)
    acct = await service.create_account(name="Cash")
    from domains.finance.schemas import ExpenseCreate

    await service.create_expense(
        ExpenseCreate(account_id=acct.id, amount=Decimal("35000"), category="food")
    )
    from datetime import date

    today = date.today()

    tool = GetMonthlySummaryTool(db_session)
    result = await tool.run(
        {"year": today.year, "month": today.month},
        granted=PermissionLevel.READ,
    )
    assert result["success"] is True
    assert result["total_expense"] == "35000.00"


async def test_tool_invalid_input_raises_tool_error(db_session: AsyncSession) -> None:
    tool = CreateExpenseTool(db_session)
    with pytest.raises(ToolError):
        await tool.run(
            {"amount": 100},  # missing account_id
            granted=PermissionLevel.EXECUTE,
            approved=True,
        )
