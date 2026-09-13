"""Finance service -- business logic (Phase 1).

All monetary logic lives here (spec RULE 4/5), uses ``Decimal``, records audit
entries for state-changing actions (spec 14), and VERIFIES writes by re-reading
the persisted row before reporting success (spec 15).

Financial writes are also idempotent when the caller supplies a key (spec 16): a
retried request replays the original transaction instead of posting a second one.

The service operates within the caller's session/transaction; the session
dependency commits on success and rolls back on error.

Spec reference: sections 7.1, 9, 14, 15, 16.
"""

from __future__ import annotations

import uuid
from datetime import date as date_type
from decimal import Decimal
from typing import Any

from core.logging import get_logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.finance.audit import write_audit
from domains.finance.models import (
    Account,
    Transaction,
    TransactionType,
)
from domains.finance.repository import AccountRepository, TransactionRepository
from domains.finance.schemas import (
    CategoryTotal,
    ExpenseCreate,
    IncomeCreate,
    MonthlySummary,
    SpendingAnomaly,
    TransferCreate,
)

_CENTS = Decimal("0.01")

logger = get_logger("chiro.finance")


def _money(value: Decimal) -> Decimal:
    """Normalize a monetary value to 2 decimal places (dialect-independent)."""
    return Decimal(value).quantize(_CENTS)


def _normalize_key(key: str | None) -> str | None:
    """Treat a blank idempotency key as absent.

    Otherwise ``""`` would be a real key that the first caller claims, and every
    later blank-keyed write would replay that unrelated transaction.
    """
    if key is None:
        return None
    return key.strip() or None


class FinanceError(Exception):
    """Domain error for invalid finance operations."""


class FinanceService:
    """Coordinates finance repositories, audit, and verification."""

    def __init__(self, session: AsyncSession, *, source: str = "api") -> None:
        self.session = session
        self.source = source
        self.accounts = AccountRepository(session)
        self.transactions = TransactionRepository(session)

    # ---- Accounts ----
    async def create_account(
        self, *, name: str, type: str = "cash", currency: str = "IDR"
    ) -> Account:
        account = Account(name=name, type=type, currency=currency, active=True)
        await self.accounts.add(account)
        await write_audit(
            self.session,
            action="finance.create_account",
            source=self.source,
            entity_type="account",
            entity_id=account.id,
            arguments={"name": name, "type": type, "currency": currency},
            result={"account_id": str(account.id)},
        )
        return account

    async def _require_account(self, account_id: uuid.UUID) -> Account:
        account = await self.accounts.get(account_id)
        if account is None:
            raise FinanceError(f"account not found: {account_id}")
        return account

    # ---- Transactions ----
    async def create_expense(
        self, data: ExpenseCreate, *, idempotency_key: str | None = None
    ) -> Transaction:
        key = _normalize_key(idempotency_key)
        expected = {
            "amount": _money(data.amount),
            "account_id": data.account_id,
            "transaction_type": TransactionType.EXPENSE,
        }
        replay = await self._replay(key, expected=expected)
        if replay is not None:
            return replay
        await self._require_account(data.account_id)
        txn = Transaction(
            date=data.date or date_type.today(),
            description=data.description,
            category=data.category,
            amount=_money(data.amount),
            transaction_type=TransactionType.EXPENSE,
            account_id=data.account_id,
            extra_data={},
            idempotency_key=key,
        )
        persisted = await self._insert(txn, key=key, expected=expected)
        if persisted is not txn:
            return persisted
        return await self._finalize_transaction(
            txn, action="finance.create_expense", arguments=data.model_dump(mode="json")
        )

    async def create_income(
        self, data: IncomeCreate, *, idempotency_key: str | None = None
    ) -> Transaction:
        key = _normalize_key(idempotency_key)
        expected = {
            "amount": _money(data.amount),
            "account_id": data.account_id,
            "transaction_type": TransactionType.INCOME,
        }
        replay = await self._replay(key, expected=expected)
        if replay is not None:
            return replay
        await self._require_account(data.account_id)
        txn = Transaction(
            date=data.date or date_type.today(),
            description=data.description,
            category=data.category,
            amount=_money(data.amount),
            transaction_type=TransactionType.INCOME,
            account_id=data.account_id,
            extra_data={},
            idempotency_key=key,
        )
        persisted = await self._insert(txn, key=key, expected=expected)
        if persisted is not txn:
            return persisted
        return await self._finalize_transaction(
            txn, action="finance.create_income", arguments=data.model_dump(mode="json")
        )

    async def create_transfer(
        self, data: TransferCreate, *, idempotency_key: str | None = None
    ) -> Transaction:
        """Record a transfer. It is NOT income/expense (spec 7.1)."""
        if data.from_account_id == data.to_account_id:
            raise FinanceError("transfer source and destination must differ")
        key = _normalize_key(idempotency_key)
        expected = {
            "amount": _money(data.amount),
            "account_id": data.from_account_id,
            "counterparty_account_id": data.to_account_id,
            "transaction_type": TransactionType.TRANSFER,
        }
        replay = await self._replay(key, expected=expected)
        if replay is not None:
            return replay
        await self._require_account(data.from_account_id)
        await self._require_account(data.to_account_id)
        txn = Transaction(
            date=data.date or date_type.today(),
            description=data.description,
            category=None,
            amount=_money(data.amount),
            transaction_type=TransactionType.TRANSFER,
            account_id=data.from_account_id,
            counterparty_account_id=data.to_account_id,
            extra_data={},
            idempotency_key=key,
        )
        persisted = await self._insert(txn, key=key, expected=expected)
        if persisted is not txn:
            return persisted
        return await self._finalize_transaction(
            txn, action="finance.create_transfer", arguments=data.model_dump(mode="json")
        )

    # ---- Idempotency (spec 16) ----
    async def _replay(
        self, key: str | None, *, expected: dict[str, Any]
    ) -> Transaction | None:
        """Return the transaction already posted under ``key``, if any.

        Reusing a key with the SAME request is a retry, and replays. Reusing it
        with a DIFFERENT amount or account is a client bug: silently returning the
        old transaction would swallow a write the caller believes happened, so it
        is rejected instead of guessed at.
        """
        if key is None:
            return None
        existing = await self.transactions.get_by_idempotency_key(key)
        if existing is None:
            return None
        mismatch = sorted(
            field
            for field, value in expected.items()
            if getattr(existing, field) != value
        )
        if mismatch:
            raise FinanceError(
                f"idempotency key {key!r} was already used for a different "
                f"transaction (differs on: {', '.join(mismatch)})"
            )
        logger.info("finance.idempotent_replay", extra={"key": key})
        return existing

    async def _insert(
        self, txn: Transaction, *, key: str | None, expected: dict[str, Any]
    ) -> Transaction:
        """Insert ``txn``, resolving a concurrent duplicate on the same key.

        The lookup in ``_replay`` cannot be sufficient on its own: two requests
        can both find nothing and then both try to insert. The unique index is
        what makes that safe -- the loser is stopped by the database and re-reads
        the winner. A SAVEPOINT contains the failure so the caller's transaction
        survives it, which a plain rollback would not.
        """
        if key is None:
            await self.transactions.add(txn)
            return txn
        try:
            async with self.session.begin_nested():
                await self.transactions.add(txn)
        except IntegrityError:
            winner = await self._replay(key, expected=expected)
            if winner is None:
                raise
            return winner
        return txn

    async def _finalize_transaction(
        self, txn: Transaction, *, action: str, arguments: dict
    ) -> Transaction:
        """Verify the write by re-reading, then audit (spec 15)."""
        persisted = await self.transactions.get(txn.id)
        if persisted is None:
            await write_audit(
                self.session,
                action=action,
                source=self.source,
                entity_type="transaction",
                entity_id=txn.id,
                arguments=arguments,
                result={"error": "verification_failed"},
                success=False,
            )
            raise FinanceError("transaction verification failed after write")
        await write_audit(
            self.session,
            action=action,
            source=self.source,
            entity_type="transaction",
            entity_id=persisted.id,
            arguments=arguments,
            result={
                "transaction_id": str(persisted.id),
                "amount": str(persisted.amount),
                "type": persisted.transaction_type.value,
            },
        )
        return persisted

    # ---- Queries (deterministic, SQL-side) ----
    async def get_balance(self, account_id: uuid.UUID) -> Decimal:
        await self._require_account(account_id)
        return _money(await self.transactions.get_balance(account_id))

    async def get_monthly_summary(self, *, year: int, month: int) -> MonthlySummary:
        income, expense = await self.transactions.monthly_totals(year, month)
        categories = await self.transactions.spending_by_category(year, month)
        return MonthlySummary(
            year=year,
            month=month,
            total_income=_money(income),
            total_expense=_money(expense),
            net=_money(income - expense),
            by_category=[
                CategoryTotal(category=cat, total=_money(total))
                for cat, total in categories
            ],
        )

    async def list_transactions(
        self, account_id: uuid.UUID, *, limit: int = 100, offset: int = 0
    ) -> list[Transaction]:
        await self._require_account(account_id)
        return await self.transactions.list_by_account(
            account_id, limit=limit, offset=offset
        )

    async def list_recent_transactions(self, *, limit: int = 20) -> list[Transaction]:
        """Most recent transactions across every account (agent-facing view)."""
        return await self.transactions.list_recent(limit=limit)

    async def get_spending_by_category(
        self, *, year: int, month: int
    ) -> list[CategoryTotal]:
        """Expense totals by category for a month, computed in SQL (spec 9)."""
        categories = await self.transactions.spending_by_category(year, month)
        return [
            CategoryTotal(category=cat, total=_money(total)) for cat, total in categories
        ]

    async def detect_spending_anomalies(
        self,
        *,
        months: int = 3,
        threshold: Decimal = Decimal("1.5"),
        min_amount: Decimal = Decimal("50000"),
        today: date_type | None = None,
    ) -> list[SpendingAnomaly]:
        """Flag categories that spent unusually much this month.

        Event detection is deterministic and happens here in code -- the LLM only
        gets to *phrase* the finding afterwards (spec section 24):

        - baseline = average spend per category over the previous ``months``
          complete months;
        - a category is anomalous when this month exceeds
          ``max(min_amount, baseline * threshold)``.

        Categories with no history are ignored, otherwise every first-time
        purchase would look like an anomaly.
        """
        if months < 1:
            raise FinanceError("months must be at least 1")
        if threshold <= 0:
            raise FinanceError("threshold must be positive")

        today = today or date_type.today()
        current = await self.transactions.spending_by_category(today.year, today.month)
        current_by_category = {cat: Decimal(total) for cat, total in current}

        history: dict[str, list[Decimal]] = {}
        year, month = today.year, today.month
        for _ in range(months):
            year, month = (year - 1, 12) if month == 1 else (year, month - 1)
            for cat, total in await self.transactions.spending_by_category(year, month):
                key = cat or "uncategorised"
                history.setdefault(key, []).append(Decimal(total))

        anomalies: list[SpendingAnomaly] = []
        for category, total in current_by_category.items():
            key = category or "uncategorised"
            past = history.get(key)
            if not past:
                continue
            baseline = _money(sum(past, Decimal("0")) / Decimal(len(past)))
            floor = max(min_amount, _money(baseline * threshold))
            if total <= floor:
                continue
            ratio = _money(total / baseline) if baseline > 0 else None
            anomalies.append(
                SpendingAnomaly(
                    category=category,
                    current_total=_money(total),
                    baseline_average=baseline,
                    ratio=ratio,
                    threshold=threshold,
                )
            )

        anomalies.sort(key=lambda a: a.current_total, reverse=True)
        return anomalies

