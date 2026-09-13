"""Tests for confirmation parsing and the pending-approval store.

These cover the half of the approval flow that decides whether a held action may
run, so they are deliberately strict about what counts as "yes".
"""

from __future__ import annotations

import uuid

import pytest
from apps.agent.approvals import PendingApprovalStore
from apps.agent.graph import AgentRunner, build_context
from domains.finance.models import Transaction
from domains.finance.service import FinanceService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.planner.extraction import is_affirmation, is_denial
from agent.planner.planner import PlannedCall


def _call(tool: str = "finance.create_expense") -> PlannedCall:
    return PlannedCall(tool=tool, arguments={"amount": "35000"})


# ---- Confirmation phrases ----
@pytest.mark.parametrize(
    "text",
    ["ya", "Ya", "ya!", "ok", "oke", "sip", "lanjut", "lanjutkan", "setuju",
     "gas", "yes", "yep", "betul", "boleh", "ya lanjut", "ok sip"],
)
def test_affirmations_are_recognised(text: str) -> None:
    assert is_affirmation(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "halo",
        "tidak",
        "batal",
        "jangan",
        # The safety-critical case: naming a NEW instruction is not an approval of
        # the previously held action.
        "ya, catat makan 35 ribu",
        # A denial word anywhere must block it.
        "ya tapi jangan catat",
        # Long sentences are never treated as a bare acknowledgement.
        "ya kemarin aku juga beli makan siang di kantin kampus dan itu lumayan",
    ],
)
def test_non_affirmations_are_rejected(text: str) -> None:
    assert is_affirmation(text) is False


@pytest.mark.parametrize("text", ["tidak", "no", "nggak", "gak", "batal", "cancel", "jangan"])
def test_denials_are_recognised(text: str) -> None:
    assert is_denial(text) is True


@pytest.mark.parametrize("text", ["ya", "ok", "halo", ""])
def test_non_denials_are_rejected(text: str) -> None:
    assert is_denial(text) is False


def test_affirmation_and_denial_are_mutually_exclusive() -> None:
    for text in ("ya", "tidak", "ok", "batal", "halo", ""):
        assert not (is_affirmation(text) and is_denial(text))


# ---- The store ----
def test_store_remembers_and_consumes() -> None:
    store = PendingApprovalStore()
    store.remember("chat-1", [_call()])

    assert store.has("chat-1") is True
    assert len(store.peek("chat-1")) == 1

    taken = store.take("chat-1")
    assert [call.tool for call in taken] == ["finance.create_expense"]
    # Consumed: an approval cannot be replayed.
    assert store.has("chat-1") is False
    assert store.take("chat-1") == ()


def test_store_is_isolated_per_conversation() -> None:
    store = PendingApprovalStore()
    store.remember("chat-1", [_call("finance.create_expense")])
    store.remember("chat-2", [_call("tasks.create_task")])

    assert [c.tool for c in store.take("chat-2")] == ["tasks.create_task"]
    assert [c.tool for c in store.peek("chat-1")] == ["finance.create_expense"]


def test_store_clears_when_nothing_is_pending() -> None:
    store = PendingApprovalStore()
    store.remember("chat-1", [_call()])
    store.remember("chat-1", [])
    assert store.has("chat-1") is False


def test_store_uses_a_default_conversation_for_missing_ids() -> None:
    store = PendingApprovalStore()
    store.remember(None, [_call()])
    assert store.has(None) is True
    assert len(store.take(None)) == 1


def test_store_is_bounded() -> None:
    store = PendingApprovalStore(max_conversations=2)
    store.remember("a", [_call()])
    store.remember("b", [_call()])
    store.remember("c", [_call()])

    assert len(store) == 2
    # The oldest conversation is evicted, which fails safe: the user is asked again.
    assert store.has("a") is False
    assert store.has("b") is True


def test_store_rejects_a_non_positive_bound() -> None:
    with pytest.raises(ValueError):
        PendingApprovalStore(max_conversations=0)


# ---- Through the pipeline ----
async def test_agent_executes_the_held_action_on_approval(
    db_session: AsyncSession,
) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    store = PendingApprovalStore()
    context = build_context(
        db_session, approvals=store, granted=PermissionLevel.EXECUTE, approved=False
    )

    held = await AgentRunner(context).run(
        "Catat makan 35 ribu.", conversation_id="chat-1"
    )
    assert held.tool_results == []
    assert store.has("chat-1") is True

    approved = await AgentRunner(context).run("ya", conversation_id="chat-1")
    assert approved.metadata["approval_decision"] == "approved"
    assert approved.approved is True
    assert [r.tool for r in approved.tool_results] == ["finance.create_expense"]
    assert approved.tool_results[0].verified is True
    assert len((await db_session.execute(select(Transaction))).scalars().all()) == 1

    # And it cannot run a second time.
    again = await AgentRunner(context).run("ya", conversation_id="chat-1")
    assert again.tool_results == []


async def test_agent_drops_the_held_action_on_denial(
    db_session: AsyncSession,
) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    store = PendingApprovalStore()
    context = build_context(
        db_session, approvals=store, granted=PermissionLevel.EXECUTE, approved=False
    )

    await AgentRunner(context).run("Catat makan 35 ribu.", conversation_id="chat-1")
    denied = await AgentRunner(context).run("tidak", conversation_id="chat-1")

    assert denied.metadata["approval_decision"] == "denied"
    assert denied.tool_results == []
    assert store.has("chat-1") is False
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_approval_does_not_cross_conversations(
    db_session: AsyncSession,
) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    store = PendingApprovalStore()
    context = build_context(
        db_session, approvals=store, granted=PermissionLevel.EXECUTE, approved=False
    )

    await AgentRunner(context).run("Catat makan 35 ribu.", conversation_id="chat-1")
    other = await AgentRunner(context).run("ya", conversation_id="chat-2")

    assert other.tool_results == []
    assert (await db_session.execute(select(Transaction))).scalars().all() == []
    assert store.has("chat-1") is True


async def test_without_a_store_a_held_action_is_just_held(
    db_session: AsyncSession,
) -> None:
    await FinanceService(db_session).create_account(name="Cash")
    context = build_context(
        db_session, granted=PermissionLevel.EXECUTE, approved=False
    )

    held = await AgentRunner(context).run("Catat makan 35 ribu.")
    assert held.pending_approval
    assert held.tool_results == []


async def test_new_instruction_containing_yes_is_planned_fresh(
    db_session: AsyncSession,
) -> None:
    """'ya, catat makan 35 ribu' records an expense rather than approving one."""
    await FinanceService(db_session).create_account(name="Cash")
    store = PendingApprovalStore()
    context = build_context(
        db_session, approvals=store, granted=PermissionLevel.EXECUTE, approved=False
    )

    await AgentRunner(context).run("Catat makan 35 ribu.", conversation_id="chat-1")
    state = await AgentRunner(context).run(
        "ya, catat makan 35 ribu", conversation_id="chat-1"
    )

    # Still held (a fresh action), not executed as an approval.
    assert state.metadata.get("approval_decision") is None
    assert state.pending_approval
    assert (await db_session.execute(select(Transaction))).scalars().all() == []
    # And the original held action is still there, unconsumed.
    assert store.has("chat-1") is True


def test_planned_call_arguments_survive_the_round_trip() -> None:
    store = PendingApprovalStore()
    account_id = uuid.uuid4()
    call = PlannedCall(
        tool="finance.create_expense",
        arguments={"account_id": str(account_id), "amount": "35000.00"},
    )
    store.remember("chat-1", [call])

    restored = store.take("chat-1")[0]
    assert restored.tool == call.tool
    assert restored.arguments == call.arguments
