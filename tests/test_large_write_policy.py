"""Large financial writes need a confirmation of their own (spec 35, Example 5).

"Tambahin pengeluaran 100 juta." must be neither silently rejected nor silently
executed. The permission ladder cannot express that on its own: a caller who
pre-approves a turn -- an HTTP client sending ``approved: true``, or a chat
channel with ``require_approval`` off -- carries ``approved=True`` for every
amount, one hundred rupiah or one hundred million.

The rule under test is that a pre-approved turn is NOT consent to an unusual
amount, while a genuine "ya" answering the question IS.
"""

from __future__ import annotations

from decimal import Decimal

from apps.agent.approvals import PendingApprovalStore
from apps.agent.context import AgentContext
from apps.agent.graph import AgentRunner
from core.config import Settings
from domains.finance.models import Transaction
from domains.finance.service import FinanceService
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.permissions.policy import requires_large_write_confirmation
from agent.tools.registry import default_registry

# The spec's own example: 100 juta, comfortably above the 10 juta default.
LARGE = "Catat makan 100 juta."
SMALL = "Catat makan 35 ribu."


async def _make_account(session: AsyncSession, name: str = "Cash") -> None:
    await FinanceService(session).create_account(name=name)


async def _count_transactions(session: AsyncSession) -> int:
    result = await session.execute(select(func.count()).select_from(Transaction))
    return result.scalar_one()


def _runner(
    session: AsyncSession,
    *,
    threshold: Decimal | None = Decimal("10000000"),
    approvals: PendingApprovalStore | None = None,
) -> AgentRunner:
    """A runner with an explicit threshold, so an ambient .env cannot change it."""
    settings = Settings(agent_large_write_threshold=threshold)
    return AgentRunner(
        AgentContext(
            session=session,
            registry=default_registry(),
            settings=settings,
            approvals=approvals,
            granted=PermissionLevel.EXECUTE,
            approved=True,
            conversation_id="test-chat",
        )
    )


# --------------------------------------------------------------------------
# The rule itself
# --------------------------------------------------------------------------
def test_amounts_below_the_threshold_pass() -> None:
    assert not requires_large_write_confirmation(
        tool="finance.create_expense", arguments={"amount": "35"},
        threshold=Decimal("10000000"),
    )


def test_amount_at_the_threshold_is_held() -> None:
    assert requires_large_write_confirmation(
        tool="finance.create_expense", arguments={"amount": "10000000"},
        threshold=Decimal("10000000"),
    )


def test_amount_above_the_threshold_is_held() -> None:
    assert requires_large_write_confirmation(
        tool="finance.create_expense", arguments={"amount": Decimal("100000000")},
        threshold=Decimal("10000000"),
    )


def test_zero_or_negative_threshold_disables_the_policy() -> None:
    for threshold in (None, Decimal("0"), Decimal("-1")):
        assert not requires_large_write_confirmation(
            tool="finance.create_expense", arguments={"amount": "999999999999"},
            threshold=threshold,
        )


def test_non_money_writes_are_never_held() -> None:
    """A large task estimate is not a reason to interrupt the user."""
    assert not requires_large_write_confirmation(
        tool="tasks.create_task", arguments={"amount": "999999999"},
        threshold=Decimal("10000000"),
    )


def test_missing_or_unreadable_amount_is_never_treated_as_large() -> None:
    """Guessing "large" here would block legitimate calls; the tool's schema
    rejects genuinely bad input one step later."""
    assert not requires_large_write_confirmation(
        tool="finance.create_expense", arguments={}, threshold=Decimal("10000000")
    )
    assert not requires_large_write_confirmation(
        tool="finance.create_expense", arguments={"amount": "banyak"},
        threshold=Decimal("10000000"),
    )


# --------------------------------------------------------------------------
# Through the real pipeline
# --------------------------------------------------------------------------
async def test_small_write_still_executes_when_pre_approved(
    db_session: AsyncSession,
) -> None:
    """The regression that matters: the policy must not block ordinary writes."""
    await _make_account(db_session)

    state = await _runner(db_session).run(SMALL)

    assert state.pending_approval == []
    assert await _count_transactions(db_session) == 1


async def test_large_write_is_held_even_when_the_caller_pre_approved(
    db_session: AsyncSession,
) -> None:
    await _make_account(db_session)

    state = await _runner(db_session).run(LARGE)

    assert state.pending_approval != []
    assert state.pending_approval[0]["tool"] == "finance.create_expense"
    assert state.pending_approval[0]["large_write"] is True
    assert await _count_transactions(db_session) == 0


async def test_the_held_write_says_why(db_session: AsyncSession) -> None:
    """An unexplained "butuh konfirmasi" reads like a bug rather than a policy."""
    await _make_account(db_session)

    state = await _runner(db_session).run(LARGE)

    assert state.final_response is not None
    assert "100000000" in state.final_response or "100 juta" in state.final_response


async def test_confirming_executes_the_held_write_exactly_once(
    db_session: AsyncSession,
) -> None:
    """The whole point of the hold: "ya" runs it, and only once."""
    await _make_account(db_session)
    approvals = PendingApprovalStore()
    runner = _runner(db_session, approvals=approvals)

    first = await runner.run(LARGE)
    assert first.pending_approval != []
    assert await _count_transactions(db_session) == 0

    second = await runner.run("ya")

    assert second.metadata.get("approval_decision") == "approved"
    assert await _count_transactions(db_session) == 1


async def test_declining_drops_the_held_write(db_session: AsyncSession) -> None:
    await _make_account(db_session)
    approvals = PendingApprovalStore()
    runner = _runner(db_session, approvals=approvals)

    await runner.run(LARGE)
    await runner.run("tidak")

    assert await _count_transactions(db_session) == 0


async def test_confirming_does_not_loop_forever(db_session: AsyncSession) -> None:
    """Re-holding on the confirmation turn would make the write unapprovable."""
    await _make_account(db_session)
    approvals = PendingApprovalStore()
    runner = _runner(db_session, approvals=approvals)

    await runner.run(LARGE)
    second = await runner.run("ya")

    assert second.pending_approval == []


async def test_disabling_the_threshold_lets_the_write_through(
    db_session: AsyncSession,
) -> None:
    await _make_account(db_session)

    state = await _runner(db_session, threshold=Decimal("0")).run(LARGE)

    assert state.pending_approval == []
    assert await _count_transactions(db_session) == 1


async def test_large_transfer_is_held_too(db_session: AsyncSession) -> None:
    await FinanceService(db_session).create_account(name="Bank")
    await FinanceService(db_session).create_account(name="Wallet")

    state = await _runner(db_session).run("transfer 50 juta dari Bank ke Wallet")

    assert state.pending_approval != []
    assert state.pending_approval[0]["tool"] == "finance.create_transfer"
    assert await _count_transactions(db_session) == 0


# --------------------------------------------------------------------------
# Over HTTP
# --------------------------------------------------------------------------
async def test_http_pre_approved_large_write_does_not_touch_the_database(
    client: AsyncClient,
) -> None:
    """The chat example, over the API: approved=true is not consent to 100 juta."""
    account = (await client.post("/api/v1/finance/accounts", json={"name": "Cash"})).json()

    response = await client.post(
        "/api/v1/agent/message",
        json={
            "message": "Catat makan 100 juta.",
            "permission_level": "execute",
            "approved": True,
            "conversation_id": "http-large-1",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["pending_approval"] != []

    listed = await client.get(f"/api/v1/finance/accounts/{account['id']}/transactions")
    assert listed.json() == []
