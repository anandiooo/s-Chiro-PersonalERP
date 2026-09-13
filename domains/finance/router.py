"""Finance API router (Phase 1).

Thin HTTP layer: validates input via Pydantic, delegates to ``FinanceService``
(never repositories/SQL directly), and returns proper status codes.

Spec reference: sections 6, 17.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from infrastructure.database.session import get_session
from sqlalchemy.ext.asyncio import AsyncSession

from domains.finance.schemas import (
    AccountCreate,
    AccountRead,
    CategoryTotal,
    ExpenseCreate,
    IncomeCreate,
    MonthlySummary,
    SpendingAnomaly,
    TransactionRead,
    TransferCreate,
)
from domains.finance.service import FinanceError, FinanceService

router = APIRouter(prefix="/finance", tags=["finance"])


def get_service(session: AsyncSession = Depends(get_session)) -> FinanceService:
    return FinanceService(session, source="api")


@router.post(
    "/accounts",
    response_model=AccountRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_account(
    payload: AccountCreate, service: FinanceService = Depends(get_service)
) -> AccountRead:
    account = await service.create_account(
        name=payload.name, type=payload.type.value, currency=payload.currency
    )
    return AccountRead.model_validate(account)


@router.get("/accounts", response_model=list[AccountRead])
async def list_accounts(
    service: FinanceService = Depends(get_service),
) -> list[AccountRead]:
    accounts = await service.accounts.list()
    return [AccountRead.model_validate(a) for a in accounts]


@router.post(
    "/transactions/expense",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_expense(
    payload: ExpenseCreate,
    service: FinanceService = Depends(get_service),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionRead:
    """Post an expense.

    Supply an ``Idempotency-Key`` header to make a retry safe: repeating the
    request with the same key replays the original transaction instead of
    posting a second one (spec 16).
    """
    try:
        txn = await service.create_expense(payload, idempotency_key=idempotency_key)
    except FinanceError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return TransactionRead.model_validate(txn)


@router.post(
    "/transactions/income",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_income(
    payload: IncomeCreate,
    service: FinanceService = Depends(get_service),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionRead:
    """Post income. See ``/transactions/expense`` for the idempotency contract."""
    try:
        txn = await service.create_income(payload, idempotency_key=idempotency_key)
    except FinanceError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return TransactionRead.model_validate(txn)


@router.post(
    "/transactions/transfer",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_transfer(
    payload: TransferCreate,
    service: FinanceService = Depends(get_service),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionRead:
    """Record a transfer. See ``/transactions/expense`` for the idempotency contract."""
    try:
        txn = await service.create_transfer(payload, idempotency_key=idempotency_key)
    except FinanceError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return TransactionRead.model_validate(txn)


@router.get(
    "/accounts/{account_id}/transactions",
    response_model=list[TransactionRead],
)
async def list_transactions(
    account_id: uuid.UUID, service: FinanceService = Depends(get_service)
) -> list[TransactionRead]:
    try:
        txns = await service.list_transactions(account_id)
    except FinanceError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return [TransactionRead.model_validate(t) for t in txns]


@router.get("/accounts/{account_id}/balance")
async def get_balance(
    account_id: uuid.UUID, service: FinanceService = Depends(get_service)
) -> dict[str, str]:
    try:
        balance = await service.get_balance(account_id)
    except FinanceError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return {"account_id": str(account_id), "balance": str(balance)}


@router.get("/summary", response_model=MonthlySummary)
async def get_summary(
    year: int, month: int, service: FinanceService = Depends(get_service)
) -> MonthlySummary:
    if not (1 <= month <= 12):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "month must be 1-12")
    return await service.get_monthly_summary(year=year, month=month)


@router.get("/spending-by-category", response_model=list[CategoryTotal])
async def get_spending_by_category(
    year: int, month: int, service: FinanceService = Depends(get_service)
) -> list[CategoryTotal]:
    """Expense totals per category for a month (aggregated in SQL)."""
    if not (1 <= month <= 12):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "month must be 1-12")
    return await service.get_spending_by_category(year=year, month=month)


@router.get("/anomalies", response_model=list[SpendingAnomaly])
async def get_spending_anomalies(
    months: int = 3,
    threshold: Decimal = Decimal("1.5"),
    min_amount: Decimal = Decimal("50000"),
    service: FinanceService = Depends(get_service),
) -> list[SpendingAnomaly]:
    """Categories spending unusually much this month (deterministic detection)."""
    try:
        return await service.detect_spending_anomalies(
            months=months, threshold=threshold, min_amount=min_amount
        )
    except FinanceError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
