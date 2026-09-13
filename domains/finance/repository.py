"""Finance repository (Phase 1).

Encapsulates all finance data access. Aggregations (balance, monthly summary,
spending-by-category) are computed in SQL, not by shipping rows to the LLM
(spec section 9). Services depend on this; routers/tools never do.

Spec reference: sections 6, 9, 18.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from core.repository import BaseRepository
from sqlalchemy import and_, case, extract, func, select

from domains.finance.models import Account, Transaction, TransactionType


class AccountRepository(BaseRepository[Account]):
    model = Account


class TransactionRepository(BaseRepository[Transaction]):
    model = Transaction

    async def list_by_account(
        self, account_id: uuid.UUID, *, limit: int = 100, offset: int = 0
    ) -> list[Transaction]:
        result = await self.session.execute(
            select(Transaction)
            .where(Transaction.account_id == account_id)
            .order_by(Transaction.date.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def list_recent(
        self, *, limit: int = 20, since: date | None = None
    ) -> list[Transaction]:
        """Most recent transactions across all accounts (compact agent view)."""
        stmt = select(Transaction)
        if since is not None:
            stmt = stmt.where(Transaction.date >= since)
        result = await self.session.execute(
            stmt.order_by(Transaction.date.desc(), Transaction.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_idempotency_key(self, key: str) -> Transaction | None:
        """Find the transaction already posted under ``key`` (spec 16).

        Used to make a retried financial write a no-op that returns the original
        transaction instead of posting a duplicate.
        """
        result = await self.session.execute(
            select(Transaction).where(Transaction.idempotency_key == key).limit(1)
        )
        return result.scalars().first()

    async def get_balance(self, account_id: uuid.UUID) -> Decimal:
        """Compute an account balance in SQL.

        income (+), expense (-), transfer OUT of this account (-), transfer INTO
        this account via counterparty (+). Transfers are never counted as income.
        """
        # Income minus expense for this account.
        signed = case(
            (Transaction.transaction_type == TransactionType.INCOME, Transaction.amount),
            (Transaction.transaction_type == TransactionType.EXPENSE, -Transaction.amount),
            (Transaction.transaction_type == TransactionType.TRANSFER, -Transaction.amount),
            else_=0,
        )
        outgoing = await self.session.execute(
            select(func.coalesce(func.sum(signed), 0)).where(
                Transaction.account_id == account_id
            )
        )
        # Transfers INTO this account (recorded on the source leg's counterparty).
        incoming = await self.session.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                and_(
                    Transaction.counterparty_account_id == account_id,
                    Transaction.transaction_type == TransactionType.TRANSFER,
                )
            )
        )
        return Decimal(outgoing.scalar_one()) + Decimal(incoming.scalar_one())

    async def monthly_totals(
        self, year: int, month: int
    ) -> tuple[Decimal, Decimal]:
        """Return (total_income, total_expense) for a month. Transfers excluded."""
        result = await self.session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.transaction_type == TransactionType.INCOME,
                                Transaction.amount,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                Transaction.transaction_type == TransactionType.EXPENSE,
                                Transaction.amount,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
            ).where(
                and_(
                    extract("year", Transaction.date) == year,
                    extract("month", Transaction.date) == month,
                )
            )
        )
        income, expense = result.one()
        return Decimal(income), Decimal(expense)

    async def spending_by_category(
        self, year: int, month: int
    ) -> list[tuple[str | None, Decimal]]:
        """Return expense totals grouped by category for a month."""
        result = await self.session.execute(
            select(
                Transaction.category,
                func.coalesce(func.sum(Transaction.amount), 0),
            )
            .where(
                and_(
                    Transaction.transaction_type == TransactionType.EXPENSE,
                    extract("year", Transaction.date) == year,
                    extract("month", Transaction.date) == month,
                )
            )
            .group_by(Transaction.category)
            .order_by(func.sum(Transaction.amount).desc())
        )
        return [(row[0], Decimal(row[1])) for row in result.all()]
