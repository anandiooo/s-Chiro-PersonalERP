"""Finance agent tools (Phase 1/3, reference implementation).

Concrete ``Tool`` subclasses that call ``FinanceService`` -- never repositories
or SQL (spec RULES 2, 6). They declare structured input schemas and permission
levels, and return compact structured results (spec 12). Permission is enforced
by the ``Tool`` base before ``_run`` executes (spec RULE 3).

These are the copy-paste template for all domain tools.

Spec reference: sections 7.1, 12, 13, 33.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from decimal import Decimal
from typing import Any

from domains.finance.schemas import ExpenseCreate, IncomeCreate, TransferCreate
from domains.finance.service import FinanceService
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool


def transaction_dict(txn: Any) -> dict[str, Any]:
    """Compact representation of a transaction (money as strings, never floats)."""
    return {
        "id": str(txn.id),
        "date": txn.date.isoformat() if txn.date else None,
        "description": txn.description,
        "category": txn.category,
        "amount": str(txn.amount),
        "type": txn.transaction_type.value,
        "account_id": str(txn.account_id),
    }


class CreateExpenseArgs(BaseModel):
    """Input schema for the create_expense tool."""

    account_id: uuid.UUID
    amount: Decimal = Field(gt=0, description="Positive magnitude, e.g. 35000")
    category: str | None = Field(default=None, max_length=80)
    description: str | None = None
    date: date_type | None = Field(
        default=None, description="Defaults to today when omitted."
    )
    idempotency_key: str | None = Field(
        default=None,
        max_length=120,
        description="Optional dedupe key. Repeating a call with the same key "
        "replays the original transaction instead of posting a duplicate.",
    )


class CreateExpenseTool(Tool[CreateExpenseArgs]):
    """Record an expense. State-changing -> EXECUTE (requires approval)."""

    name = "finance.create_expense"
    description = "Record a new expense transaction for an account."
    input_model = CreateExpenseArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: CreateExpenseArgs) -> dict[str, Any]:
        txn = await self._service.create_expense(
            ExpenseCreate(
                account_id=args.account_id,
                amount=args.amount,
                category=args.category,
                description=args.description,
                date=args.date,
            ),
            idempotency_key=args.idempotency_key,
        )
        return {
            "success": True,
            "transaction_id": str(txn.id),
            "amount": str(txn.amount),
            "category": txn.category,
            "type": txn.transaction_type.value,
        }


class CreateIncomeArgs(BaseModel):
    """Input schema for the create_income tool."""

    account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    category: str | None = Field(default=None, max_length=80)
    description: str | None = None
    date: date_type | None = None
    idempotency_key: str | None = Field(
        default=None,
        max_length=120,
        description="Optional dedupe key. Repeating a call with the same key "
        "replays the original transaction instead of posting a duplicate.",
    )


class CreateIncomeTool(Tool[CreateIncomeArgs]):
    """Record income. State-changing -> EXECUTE (requires approval)."""

    name = "finance.create_income"
    description = "Record income (salary, bonus, refund...) for an account."
    input_model = CreateIncomeArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: CreateIncomeArgs) -> dict[str, Any]:
        txn = await self._service.create_income(
            IncomeCreate(
                account_id=args.account_id,
                amount=args.amount,
                category=args.category,
                description=args.description,
                date=args.date,
            ),
            idempotency_key=args.idempotency_key,
        )
        return {
            "success": True,
            "transaction_id": str(txn.id),
            "amount": str(txn.amount),
            "category": txn.category,
            "type": txn.transaction_type.value,
        }


class CreateTransferArgs(BaseModel):
    """Input schema for the create_transfer tool."""

    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    description: str | None = None
    date: date_type | None = None
    idempotency_key: str | None = Field(
        default=None,
        max_length=120,
        description="Optional dedupe key. Repeating a call with the same key "
        "replays the original transaction instead of posting a duplicate.",
    )


class CreateTransferTool(Tool[CreateTransferArgs]):
    """Move money between accounts.

    A transfer is NOT income or expense (spec 7.1). EXECUTE -> approval-gated.
    """

    name = "finance.create_transfer"
    description = (
        "Move money between two accounts. Recorded as a transfer, never as "
        "income or expense."
    )
    input_model = CreateTransferArgs
    permission_level = PermissionLevel.EXECUTE

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: CreateTransferArgs) -> dict[str, Any]:
        txn = await self._service.create_transfer(
            TransferCreate(
                from_account_id=args.from_account_id,
                to_account_id=args.to_account_id,
                amount=args.amount,
                description=args.description,
                date=args.date,
            ),
            idempotency_key=args.idempotency_key,
        )
        return {
            "success": True,
            "transaction_id": str(txn.id),
            "amount": str(txn.amount),
            "type": txn.transaction_type.value,
            "from_account_id": str(args.from_account_id),
            "to_account_id": str(args.to_account_id),
        }


class AccountArgs(BaseModel):
    """Input schema for account-scoped read tools."""

    account_id: uuid.UUID


class GetBalanceTool(Tool[AccountArgs]):
    """Read an account balance. Read-only -> READ (no approval)."""

    name = "finance.get_balance"
    description = "Return the current balance of one account."
    input_model = AccountArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: AccountArgs) -> dict[str, Any]:
        balance = await self._service.get_balance(args.account_id)
        return {
            "success": True,
            "account_id": str(args.account_id),
            "balance": str(balance),
        }


class MonthlySummaryArgs(BaseModel):
    """Input schema for the get_monthly_summary tool."""

    year: int = Field(ge=1970, le=9999)
    month: int = Field(ge=1, le=12)


class GetMonthlySummaryTool(Tool[MonthlySummaryArgs]):
    """Read a month's finance summary. Read-only -> READ (no approval)."""

    name = "finance.get_monthly_summary"
    description = "Return total income, expense, net, and spending by category for a month."
    input_model = MonthlySummaryArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: MonthlySummaryArgs) -> dict[str, Any]:
        summary = await self._service.get_monthly_summary(
            year=args.year, month=args.month
        )
        return {
            "success": True,
            "year": summary.year,
            "month": summary.month,
            "total_income": str(summary.total_income),
            "total_expense": str(summary.total_expense),
            "net": str(summary.net),
            "by_category": [
                {"category": c.category, "total": str(c.total)}
                for c in summary.by_category
            ],
        }


class GetSpendingByCategoryArgs(BaseModel):
    """Input schema for the get_spending_by_category tool."""

    year: int = Field(ge=1970, le=9999)
    month: int = Field(ge=1, le=12)


class GetSpendingByCategoryTool(Tool[GetSpendingByCategoryArgs]):
    """Read expense totals grouped by category. Read-only -> READ."""

    name = "finance.get_spending_by_category"
    description = "Return this month's expense totals grouped by category."
    input_model = GetSpendingByCategoryArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: GetSpendingByCategoryArgs) -> dict[str, Any]:
        totals = await self._service.get_spending_by_category(
            year=args.year, month=args.month
        )
        return {
            "success": True,
            "year": args.year,
            "month": args.month,
            "by_category": [
                {"category": c.category, "total": str(c.total)} for c in totals
            ],
        }


class ListTransactionsArgs(BaseModel):
    """Input schema for the list_transactions tool."""

    account_id: uuid.UUID | None = None
    limit: int = Field(default=10, ge=1, le=50)


class ListTransactionsTool(Tool[ListTransactionsArgs]):
    """List recent transactions. Read-only -> READ (no approval)."""

    name = "finance.list_transactions"
    description = (
        "List recent transactions, newest first. Omit account_id for all accounts."
    )
    input_model = ListTransactionsArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: ListTransactionsArgs) -> dict[str, Any]:
        if args.account_id is not None:
            txns = await self._service.list_transactions(
                args.account_id, limit=args.limit
            )
        else:
            txns = await self._service.list_recent_transactions(limit=args.limit)
        return {
            "success": True,
            "count": len(txns),
            "transactions": [transaction_dict(t) for t in txns],
        }


class DetectAnomaliesArgs(BaseModel):
    """Input schema for the detect_spending_anomalies tool."""

    months: int = Field(default=3, ge=1, le=24)
    threshold: Decimal = Field(default=Decimal("1.5"), gt=0)
    min_amount: Decimal = Field(default=Decimal("50000"), ge=0)


class DetectSpendingAnomaliesTool(Tool[DetectAnomaliesArgs]):
    """Flag unusual spending. Detection is deterministic -> READ."""

    name = "finance.detect_spending_anomalies"
    description = (
        "Detect categories whose spending this month is unusually high versus "
        "the previous months' average."
    )
    input_model = DetectAnomaliesArgs
    permission_level = PermissionLevel.READ

    def __init__(self, session: AsyncSession, *, source: str = "agent") -> None:
        self._service = FinanceService(session, source=source)

    async def _run(self, args: DetectAnomaliesArgs) -> dict[str, Any]:
        anomalies = await self._service.detect_spending_anomalies(
            months=args.months, threshold=args.threshold, min_amount=args.min_amount
        )
        return {
            "success": True,
            "count": len(anomalies),
            "anomalies": [
                {
                    "category": a.category,
                    "current_total": str(a.current_total),
                    "baseline_average": str(a.baseline_average),
                    "ratio": str(a.ratio) if a.ratio is not None else None,
                }
                for a in anomalies
            ],
        }
