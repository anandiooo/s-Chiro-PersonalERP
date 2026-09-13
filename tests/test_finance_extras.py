"""Tests for the extended finance surface (Phase 1 remainder + Phase 3 tools).

Covers what TASK.md still listed as missing: income/transfer HTTP paths,
spending-by-category, anomaly detection and the new agent tools.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from domains.finance.models import Account
from domains.finance.schemas import ExpenseCreate
from domains.finance.service import FinanceError, FinanceService
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionDenied, PermissionLevel
from agent.tools.finance.tools import (
    CreateIncomeTool,
    CreateTransferTool,
    DetectSpendingAnomaliesTool,
    GetBalanceTool,
    GetSpendingByCategoryTool,
    ListTransactionsTool,
)


async def _accounts(
    session: AsyncSession, names: tuple[str, ...] = ("Cash",)
) -> list[Account]:
    service = FinanceService(session)
    return [await service.create_account(name=name) for name in names]


# ---- Income / transfer over HTTP (previously untested at the HTTP layer) ----
async def test_income_over_http(client: AsyncClient) -> None:
    account_id = (
        await client.post("/api/v1/finance/accounts", json={"name": "Cash"})
    ).json()["id"]

    response = await client.post(
        "/api/v1/finance/transactions/income",
        json={"account_id": account_id, "amount": "5000000", "category": "salary"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["transaction_type"] == "income"
    assert body["amount"] == "5000000.00"


async def test_transfer_over_http(client: AsyncClient) -> None:
    cash = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()["id"]
    bank = (await client.post("/api/v1/finance/accounts", json={"name": "Bank"})).json()["id"]

    response = await client.post(
        "/api/v1/finance/transactions/transfer",
        json={"from_account_id": cash, "to_account_id": bank, "amount": "250000"},
    )
    assert response.status_code == 201
    assert response.json()["transaction_type"] == "transfer"
    assert response.json()["counterparty_account_id"] == bank

    balances = {
        path: (await client.get(f"/api/v1/finance/accounts/{path}/balance")).json()["balance"]
        for path in (cash, bank)
    }
    assert balances[cash] == "-250000.00"
    assert balances[bank] == "250000.00"


async def test_transfer_to_same_account_is_rejected(client: AsyncClient) -> None:
    cash = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()["id"]
    response = await client.post(
        "/api/v1/finance/transactions/transfer",
        json={"from_account_id": cash, "to_account_id": cash, "amount": "1000"},
    )
    assert response.status_code == 400


# ---- Spending by category & anomalies ----
async def test_spending_by_category_service_and_endpoint(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date.today()
    account = (await _accounts(db_session))[0]
    service = FinanceService(db_session)
    await service.create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("35000"), category="food")
    )
    await service.create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("15000"), category="transport")
    )

    totals = await service.get_spending_by_category(year=today.year, month=today.month)
    by_category = {total.category: total.total for total in totals}
    assert by_category == {"food": Decimal("35000.00"), "transport": Decimal("15000.00")}

    response = await client.get(
        "/api/v1/finance/spending-by-category",
        params={"year": today.year, "month": today.month},
    )
    assert response.status_code == 200
    assert {row["category"] for row in response.json()} == {"food", "transport"}


async def test_anomaly_detection_flags_an_unusual_month(
    db_session: AsyncSession,
) -> None:
    today = date(2026, 9, 14)
    account = (await _accounts(db_session))[0]
    service = FinanceService(db_session)

    for month in (6, 7, 8):
        await service.create_expense(
            ExpenseCreate(
                account_id=account.id,
                amount=Decimal("100000"),
                category="food",
                date=date(2026, month, 10),
            )
        )
    await service.create_expense(
        ExpenseCreate(
            account_id=account.id,
            amount=Decimal("900000"),
            category="food",
            date=date(2026, 9, 3),
        )
    )

    anomalies = await service.detect_spending_anomalies(today=today)
    assert len(anomalies) == 1
    anomaly = anomalies[0]
    assert anomaly.category == "food"
    assert anomaly.current_total == Decimal("900000.00")
    assert anomaly.baseline_average == Decimal("100000.00")
    assert anomaly.ratio == Decimal("9.00")


async def test_anomaly_detection_ignores_new_categories_and_small_amounts(
    db_session: AsyncSession,
) -> None:
    today = date(2026, 9, 14)
    account = (await _accounts(db_session))[0]
    service = FinanceService(db_session)

    # A brand-new category has no baseline -> not an anomaly.
    await service.create_expense(
        ExpenseCreate(
            account_id=account.id,
            amount=Decimal("500000"),
            category="brand new",
            date=date(2026, 9, 3),
        )
    )
    # Spending below the floor is never reported.
    await service.create_expense(
        ExpenseCreate(
            account_id=account.id,
            amount=Decimal("10000"),
            category="snacks",
            date=date(2026, 9, 3),
        )
    )
    assert await service.detect_spending_anomalies(today=today) == []


async def test_anomaly_detection_validates_parameters(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    with pytest.raises(FinanceError):
        await service.detect_spending_anomalies(months=0)
    with pytest.raises(FinanceError):
        await service.detect_spending_anomalies(threshold=Decimal("0"))


async def test_anomalies_endpoint(client: AsyncClient) -> None:
    response = await client.get("/api/v1/finance/anomalies")
    assert response.status_code == 200
    assert response.json() == []


# ---- New agent tools ----
async def test_create_income_tool_requires_approval(db_session: AsyncSession) -> None:
    account = (await _accounts(db_session))[0]
    tool = CreateIncomeTool(db_session)
    with pytest.raises(PermissionDenied):
        await tool.run(
            {"account_id": str(account.id), "amount": "100000"},
            granted=PermissionLevel.EXECUTE,
            approved=False,
        )


async def test_create_income_and_transfer_tools(db_session: AsyncSession) -> None:
    cash, bank = await _accounts(db_session, ("Cash", "Bank"))

    income = await CreateIncomeTool(db_session).run(
        {"account_id": str(cash.id), "amount": "5000000", "category": "salary"},
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert income["type"] == "income"

    transfer = await CreateTransferTool(db_session).run(
        {
            "from_account_id": str(cash.id),
            "to_account_id": str(bank.id),
            "amount": "1000000",
        },
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert transfer["type"] == "transfer"

    balance = await GetBalanceTool(db_session).run(
        {"account_id": str(cash.id)}, granted=PermissionLevel.READ
    )
    assert balance["balance"] == "4000000.00"


async def test_read_tools_are_compact_and_read_only(db_session: AsyncSession) -> None:
    account = (await _accounts(db_session))[0]
    await FinanceService(db_session).create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("35000"), category="food")
    )
    today = date.today()

    listed = await ListTransactionsTool(db_session).run(
        {"limit": 5}, granted=PermissionLevel.READ
    )
    assert listed["count"] == 1
    assert listed["transactions"][0]["amount"] == "35000.00"
    assert listed["transactions"][0]["type"] == "expense"
    assert "extra_data" not in listed["transactions"][0]

    by_category = await GetSpendingByCategoryTool(db_session).run(
        {"year": today.year, "month": today.month}, granted=PermissionLevel.READ
    )
    assert by_category["by_category"][0]["category"] == "food"

    anomalies = await DetectSpendingAnomaliesTool(db_session).run(
        {}, granted=PermissionLevel.READ
    )
    assert anomalies["count"] == 0


async def test_list_transactions_tool_scopes_to_an_account(
    db_session: AsyncSession,
) -> None:
    cash, bank = await _accounts(db_session, ("Cash", "Bank"))
    service = FinanceService(db_session)
    await service.create_expense(
        ExpenseCreate(account_id=cash.id, amount=Decimal("10000"), category="food")
    )
    await service.create_expense(
        ExpenseCreate(account_id=bank.id, amount=Decimal("20000"), category="food")
    )

    scoped = await ListTransactionsTool(db_session).run(
        {"account_id": str(bank.id)}, granted=PermissionLevel.READ
    )
    assert scoped["count"] == 1
    assert scoped["transactions"][0]["amount"] == "20000.00"


async def test_expense_tool_accepts_an_explicit_date(db_session: AsyncSession) -> None:
    account = (await _accounts(db_session))[0]
    from agent.tools.finance.tools import CreateExpenseTool

    yesterday = date.today() - timedelta(days=1)
    result = await CreateExpenseTool(db_session).run(
        {
            "account_id": str(account.id),
            "amount": "35000",
            "category": "food",
            "date": yesterday.isoformat(),
        },
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert result["success"] is True

    from domains.finance.models import Transaction

    txn = await db_session.get(Transaction, uuid.UUID(result["transaction_id"]))
    assert txn is not None and txn.date == yesterday
