"""Idempotency for financial writes (spec section 16).

"For financial writes, idempotency is important." A retried request -- a Telegram
webhook redelivered, an operator pressing retry, a flaky mobile client -- must not
post the same expense twice.

These tests pin the three things that make that true:

1. a repeated key replays the original transaction instead of inserting;
2. the unique index, not the pre-check, is what survives a real race;
3. reusing a key for a *different* write is an error, never a silent no-op.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from domains.finance.models import Transaction
from domains.finance.schemas import ExpenseCreate, IncomeCreate, TransferCreate
from domains.finance.service import FinanceError, FinanceService
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.finance.tools import CreateExpenseTool


async def _account_id(service: FinanceService, name: str = "Cash") -> uuid.UUID:
    account = await service.create_account(name=name, type="cash", currency="IDR")
    return account.id


async def _count_transactions(session: AsyncSession) -> int:
    result = await session.execute(select(func.count()).select_from(Transaction))
    return result.scalar_one()


# ---- Service ----


async def test_repeated_key_replays_instead_of_inserting(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    account_id = await _account_id(service)

    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"), category="food")
    first = await service.create_expense(payload, idempotency_key="retry-1")
    second = await service.create_expense(payload, idempotency_key="retry-1")

    assert second.id == first.id
    assert await _count_transactions(db_session) == 1


async def test_replay_does_not_write_a_second_audit_entry(db_session: AsyncSession) -> None:
    """Only the write is audited (spec 14). A replay changed nothing."""
    from domains.finance.models import AuditLog

    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"))

    await service.create_expense(payload, idempotency_key="audit-1")
    await service.create_expense(payload, idempotency_key="audit-1")

    result = await db_session.execute(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "finance.create_expense")
    )
    assert result.scalar_one() == 1


async def test_distinct_keys_both_post(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"))

    first = await service.create_expense(payload, idempotency_key="a")
    second = await service.create_expense(payload, idempotency_key="b")

    assert first.id != second.id
    assert await _count_transactions(db_session) == 2


async def test_omitting_the_key_keeps_the_old_behaviour(db_session: AsyncSession) -> None:
    """Two identical calls with no key are two real expenses, not one."""
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"))

    first = await service.create_expense(payload)
    second = await service.create_expense(payload)

    assert first.id != second.id
    assert await _count_transactions(db_session) == 2


async def test_blank_key_is_treated_as_absent(db_session: AsyncSession) -> None:
    """Otherwise "" would be a key the first caller claims, and later blank-keyed
    writes would replay that unrelated transaction."""
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"))

    first = await service.create_expense(payload, idempotency_key="   ")
    second = await service.create_expense(payload, idempotency_key="")

    assert first.id != second.id
    assert await _count_transactions(db_session) == 2


async def test_key_reused_for_a_different_amount_is_rejected(
    db_session: AsyncSession,
) -> None:
    """A client bug must not be swallowed as a successful replay."""
    service = FinanceService(db_session)
    account_id = await _account_id(service)

    await service.create_expense(
        ExpenseCreate(account_id=account_id, amount=Decimal("35000")),
        idempotency_key="conflict-1",
    )

    with pytest.raises(FinanceError, match="different transaction"):
        await service.create_expense(
            ExpenseCreate(account_id=account_id, amount=Decimal("99000")),
            idempotency_key="conflict-1",
        )

    assert await _count_transactions(db_session) == 1


async def test_transfer_replays(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    source = await _account_id(service, "Bank")
    destination = await _account_id(service, "Wallet")
    payload = TransferCreate(
        from_account_id=source, to_account_id=destination, amount=Decimal("50000")
    )

    first = await service.create_transfer(payload, idempotency_key="move-1")
    second = await service.create_transfer(payload, idempotency_key="move-1")

    assert second.id == first.id
    assert await _count_transactions(db_session) == 1


async def test_income_replays(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = IncomeCreate(account_id=account_id, amount=Decimal("1000000"))

    first = await service.create_income(payload, idempotency_key="salary-1")
    second = await service.create_income(payload, idempotency_key="salary-1")

    assert second.id == first.id
    assert await _count_transactions(db_session) == 1


async def test_concurrent_duplicate_is_caught_by_the_unique_index(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pre-check cannot be relied on; the index is the actual guarantee.

    Two writers can both find nothing and both try to insert -- which is exactly
    what is simulated here by making the first pre-check miss. Without the unique
    index this test would produce two rows.
    """
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    payload = ExpenseCreate(account_id=account_id, amount=Decimal("35000"))

    winner = await service.create_expense(payload, idempotency_key="race-1")

    real_replay = FinanceService._replay
    calls = {"n": 0}

    async def stale_once(self, key, *, expected):
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # the stale read the real race would produce
        return await real_replay(self, key, expected=expected)

    monkeypatch.setattr(FinanceService, "_replay", stale_once)

    loser = await service.create_expense(payload, idempotency_key="race-1")

    # Two calls means the second came from the IntegrityError handler: the insert
    # really did hit the index and recover, rather than the pre-check saving us.
    assert calls["n"] == 2
    assert loser.id == winner.id
    assert await _count_transactions(db_session) == 1


# ---- HTTP ----


async def test_idempotency_key_header_makes_http_retry_safe(client: AsyncClient) -> None:
    account = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()
    payload = {"account_id": account["id"], "amount": "35000", "category": "food"}
    headers = {"Idempotency-Key": "http-retry-1"}

    first = await client.post(
        "/api/v1/finance/transactions/expense", json=payload, headers=headers
    )
    second = await client.post(
        "/api/v1/finance/transactions/expense", json=payload, headers=headers
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    listed = await client.get(f"/api/v1/finance/accounts/{account['id']}/transactions")
    assert len(listed.json()) == 1


async def test_http_key_conflict_is_a_400(client: AsyncClient) -> None:
    account = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()
    headers = {"Idempotency-Key": "http-conflict-1"}

    await client.post(
        "/api/v1/finance/transactions/expense",
        json={"account_id": account["id"], "amount": "35000"},
        headers=headers,
    )
    conflicting = await client.post(
        "/api/v1/finance/transactions/expense",
        json={"account_id": account["id"], "amount": "99000"},
        headers=headers,
    )

    assert conflicting.status_code == 400


async def test_http_without_a_key_still_posts_twice(client: AsyncClient) -> None:
    """The header is opt-in; the plain contract is unchanged."""
    account = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()
    payload = {"account_id": account["id"], "amount": "35000"}

    first = await client.post("/api/v1/finance/transactions/expense", json=payload)
    second = await client.post("/api/v1/finance/transactions/expense", json=payload)

    assert first.json()["id"] != second.json()["id"]


# ---- Agent tool ----


async def test_expense_tool_replays_on_the_same_key(db_session: AsyncSession) -> None:
    service = FinanceService(db_session)
    account_id = await _account_id(service)
    tool = CreateExpenseTool(db_session)
    args = {
        "account_id": str(account_id),
        "amount": 35000,
        "category": "food",
        "idempotency_key": "tool-retry-1",
    }

    first = await tool.run(args, granted=PermissionLevel.EXECUTE, approved=True)
    second = await tool.run(args, granted=PermissionLevel.EXECUTE, approved=True)

    assert first["transaction_id"] == second["transaction_id"]
    assert await _count_transactions(db_session) == 1
