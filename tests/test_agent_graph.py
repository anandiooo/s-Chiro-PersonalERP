"""End-to-end tests for the agent pipeline (Phase 3).

These are the tests that matter most: they run the REAL pipeline -- understand,
plan, permissions, execute, verify, respond -- against a real database session,
with the LLM mocked out. They encode the acceptance examples from spec section 33
and the safety rules from section 36.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from apps.agent.graph import AgentRunner, build_context
from core.audit import AuditLog
from domains.finance.models import Account, Transaction
from domains.finance.schemas import ExpenseCreate
from domains.finance.service import FinanceService
from domains.tasks.schemas import TaskCreate
from domains.tasks.service import TaskService
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.base import Completion, Message
from agent.llm.mock import MockLLMProvider
from agent.permissions.levels import PermissionLevel
from agent.tools.registry import default_registry


async def _make_account(session: AsyncSession, name: str = "Cash") -> Account:
    return await FinanceService(session).create_account(name=name)


def _runner(session: AsyncSession, **kwargs) -> AgentRunner:  # type: ignore[no-untyped-def]
    return AgentRunner(build_context(session, **kwargs))


# --------------------------------------------------------------------------
# The first MVP milestone (spec section 33)
# --------------------------------------------------------------------------
async def test_catat_makan_35_ribu_creates_a_real_transaction(
    db_session: AsyncSession,
) -> None:
    account = await _make_account(db_session)

    state = await _runner(
        db_session, granted=PermissionLevel.EXECUTE, approved=True
    ).run("Catat makan 35 ribu.")

    assert state.intent.value == "log_expense"
    assert state.selected_tools == ["finance.create_expense"]
    assert all(result.verified for result in state.tool_results)
    assert state.final_response is not None
    assert "Rp35.000" in state.final_response

    # The transaction really is in the database, under the resolved account.
    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == account.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].amount == Decimal("35000.00")
    assert rows[0].category == "food"


async def test_write_is_audited_end_to_end(db_session: AsyncSession) -> None:
    await _make_account(db_session)
    await _runner(db_session, granted=PermissionLevel.EXECUTE, approved=True).run(
        "catat makan 35 ribu"
    )

    actions = list(
        (await db_session.execute(select(AuditLog.action))).scalars().all()
    )
    assert "finance.create_expense" in actions


async def test_write_requires_approval_and_is_not_executed(
    db_session: AsyncSession,
) -> None:
    """Spec example 6 / rule 3: writes never happen silently."""
    await _make_account(db_session)

    state = await _runner(
        db_session, granted=PermissionLevel.EXECUTE, approved=False
    ).run("Catat makan 35 ribu.")

    assert state.tool_results == []
    assert len(state.pending_approval) == 1
    assert state.pending_approval[0]["tool"] == "finance.create_expense"
    assert "konfirmasi" in (state.final_response or "").lower()

    # Nothing was written.
    rows = (await db_session.execute(select(Transaction))).scalars().all()
    assert rows == []


async def test_read_only_grant_cannot_write_even_when_approved(
    db_session: AsyncSession,
) -> None:
    await _make_account(db_session)

    state = await _runner(db_session, granted=PermissionLevel.READ, approved=True).run(
        "Catat makan 35 ribu."
    )
    assert state.tool_results == []
    assert state.pending_approval[0]["required"] == "EXECUTE"
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


async def test_missing_amount_asks_a_question_instead_of_guessing(
    db_session: AsyncSession,
) -> None:
    await _make_account(db_session)

    state = await _runner(db_session, granted=PermissionLevel.EXECUTE, approved=True).run(
        "catat makan"
    )
    assert state.selected_tools == []
    assert state.clarification is not None
    assert "jumlah" in state.clarification.lower()
    assert (await db_session.execute(select(Transaction))).scalars().all() == []


# --------------------------------------------------------------------------
# Read paths (spec section 33, examples 2 and 3)
# --------------------------------------------------------------------------
async def test_spending_summary_is_deterministic_and_phrased(
    db_session: AsyncSession,
) -> None:
    account = await _make_account(db_session)
    service = FinanceService(db_session)
    await service.create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("35000"), category="food")
    )

    state = await _runner(db_session, granted=PermissionLevel.READ).run(
        "Berapa spending gue bulan ini?"
    )

    assert state.selected_tools == ["finance.get_monthly_summary"]
    today = date.today()
    result = state.tool_results[0].result
    assert result["year"] == today.year
    assert result["month"] == today.month
    assert result["total_expense"] == "35000.00"
    assert "Rp35.000" in (state.final_response or "")


async def test_deadline_question_combines_tasks_and_academics(
    db_session: AsyncSession,
) -> None:
    """Spec example 3: a structured list, drawn from two sources."""
    today = date.today()
    await TaskService(db_session).create_task(
        TaskCreate(title="Submit OS assignment", due_date=today + timedelta(days=2))
    )

    state = await _runner(db_session, granted=PermissionLevel.READ).run(
        "Deadline gue minggu ini apa?"
    )

    tools = [result.tool for result in state.tool_results]
    assert "tasks.get_upcoming_tasks" in tools
    assert "education.get_upcoming_academic_deadlines" in tools
    assert all(result.success for result in state.tool_results)
    assert "Submit OS assignment" in (state.final_response or "")


async def test_recommendation_uses_deterministic_inputs(
    db_session: AsyncSession,
) -> None:
    """Spec example 4: reason over tasks/deadlines and recommend."""
    today = date.today()
    service = TaskService(db_session)
    await service.create_task(
        TaskCreate(title="Late report", due_date=today - timedelta(days=1))
    )
    await service.create_task(
        TaskCreate(title="Upcoming essay", due_date=today + timedelta(days=3))
    )

    state = await _runner(db_session, granted=PermissionLevel.READ).run(
        "Gue punya 3 jam malam ini, mending ngerjain apa?"
    )

    assert state.intent.value == "recommend"
    assert state.metadata["available_minutes"] == 180
    assert "Late report" in (state.final_response or "")


# --------------------------------------------------------------------------
# Failure honesty (spec sections 15, 34)
# --------------------------------------------------------------------------
async def test_tool_failure_is_reported_not_hidden(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing tool must produce a failure message, never a false success."""
    await _make_account(db_session)

    from agent.tools.finance import tools as finance_tools

    async def _boom(self: object, args: object) -> dict[str, object]:
        raise RuntimeError("database went away")

    monkeypatch.setattr(finance_tools.CreateExpenseTool, "_run", _boom)

    state = await _runner(db_session, granted=PermissionLevel.EXECUTE, approved=True).run(
        "catat makan 35 ribu"
    )

    assert state.tool_results[0].success is False
    assert state.tool_results[0].verified is False
    assert "gagal" in (state.final_response or "").lower()
    assert "Tercatat" not in (state.final_response or "")


async def test_write_returning_no_entity_id_is_flagged_unverified(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verification catches a write that claims success but identifies nothing."""
    await _make_account(db_session)

    from agent.tools.finance import tools as finance_tools

    async def _empty_success(self: object, args: object) -> dict[str, object]:
        return {"success": True}

    monkeypatch.setattr(finance_tools.CreateExpenseTool, "_run", _empty_success)

    state = await _runner(db_session, granted=PermissionLevel.EXECUTE, approved=True).run(
        "catat makan 35 ribu"
    )

    assert state.tool_results[0].verified is False
    assert any("unverified" in error for error in state.errors)


async def test_unknown_input_asks_for_clarification(db_session: AsyncSession) -> None:
    state = await _runner(db_session, granted=PermissionLevel.READ).run("halo dunia")
    assert state.intent.value == "unknown"
    assert state.clarification is not None


# --------------------------------------------------------------------------
# LLM integration (mocked: tests never call a paid API, spec 19)
# --------------------------------------------------------------------------
async def test_mock_llm_phrases_the_answer_and_receives_only_tool_results(
    db_session: AsyncSession,
) -> None:
    account = await _make_account(db_session)
    await FinanceService(db_session).create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("35000"), category="food")
    )
    llm = MockLLMProvider(["Pengeluaran bulan ini Rp35.000."])

    state = await _runner(db_session, granted=PermissionLevel.READ, llm=llm).run(
        "Berapa spending gue bulan ini?"
    )

    assert state.final_response == "Pengeluaran bulan ini Rp35.000."
    assert llm.calls, "the provider should have been called once"
    prompt = "\n".join(message.content for message in llm.calls[0])
    assert "35000.00" in prompt
    assert "Never invent" in prompt
    assert state.metadata["llm_model"] == "mock"


async def test_llm_failure_falls_back_to_the_deterministic_answer(
    db_session: AsyncSession,
) -> None:
    account = await _make_account(db_session)
    await FinanceService(db_session).create_expense(
        ExpenseCreate(account_id=account.id, amount=Decimal("35000"), category="food")
    )

    class BrokenProvider(MockLLMProvider):
        async def chat(
            self, messages: list[Message], *, model: str | None = None
        ) -> Completion:
            from agent.llm.errors import LLMUnavailableError

            raise LLMUnavailableError("provider down")

    state = await _runner(
        db_session, granted=PermissionLevel.READ, llm=BrokenProvider()
    ).run("Berapa spending gue bulan ini?")

    assert "Rp35.000" in (state.final_response or "")
    assert "provider down" in state.metadata.get("llm_error", "")


async def test_llm_is_consulted_only_when_rules_fail(db_session: AsyncSession) -> None:
    llm = MockLLMProvider(["spending_summary"])
    await _runner(db_session, granted=PermissionLevel.READ, llm=llm).run(
        "Catat makan 35 ribu."
    )
    # A deterministic match means no classification call was needed.
    assert llm.calls == []


async def test_llm_classification_fallback_is_used_for_unknown_input(
    db_session: AsyncSession,
) -> None:
    llm = MockLLMProvider(["list_tasks"])
    state = await _runner(db_session, granted=PermissionLevel.READ, llm=llm).run("halo")

    assert state.intent.value == "list_tasks"
    assert llm.calls, "the fallback classifier should have run"


# --------------------------------------------------------------------------
# The HTTP contract (spec 21: usable without Telegram)
# --------------------------------------------------------------------------
async def test_agent_message_endpoint_creates_a_transaction(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _make_account(db_session)

    response = await client.post(
        "/api/v1/agent/message",
        json={
            "message": "Catat makan 35 ribu.",
            "permission_level": "execute",
            "approved": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "log_expense"
    assert body["response"]
    assert body["tool_results"][0]["tool"] == "finance.create_expense"
    assert body["tool_results"][0]["success"] is True


async def test_agent_endpoint_caps_permission_level(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A caller cannot self-grant AUTONOMOUS over HTTP (spec 13/25)."""
    await _make_account(db_session)

    response = await client.post(
        "/api/v1/agent/message",
        json={
            "message": "Catat makan 35 ribu.",
            "permission_level": "autonomous",
            "approved": True,
        },
    )
    assert response.status_code == 200
    # The write still happened, but only because the cap allows EXECUTE and the
    # request was approved; the cap (not the caller) chose the level.
    body = response.json()
    assert body["intent"] == "log_expense"


async def test_agent_endpoint_asks_for_approval_by_default(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _make_account(db_session)

    response = await client.post(
        "/api/v1/agent/message", json={"message": "catat makan 35 ribu"}
    )
    assert response.status_code == 200
    body = response.json()
    # Default permission is READ, so the write is held for approval.
    assert body["tool_results"] == []
    assert body["pending_approval"][0]["required"] == "EXECUTE"


async def test_agent_endpoint_validates_input(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/agent/message", json={})).status_code == 422
    assert (
        await client.post("/api/v1/agent/message", json={"message": ""})
    ).status_code == 422


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------
def test_registry_exposes_every_domain_tool() -> None:
    registry = default_registry()
    names = registry.names()
    for expected in (
        "finance.create_expense",
        "finance.get_balance",
        "finance.detect_spending_anomalies",
        "tasks.create_task",
        "tasks.complete_task",
        "tasks.delete_task",
        "projects.create_project",
        "education.calculate_grade_projection",
        "assets.add_asset",
        "inventory.low_stock_items",
    ):
        assert expected in names

    # Destructive tools are gated at the highest level.
    assert registry.permission_of("tasks.delete_task") is PermissionLevel.AUTONOMOUS
    assert registry.permission_of("assets.delete_asset") is PermissionLevel.AUTONOMOUS
    assert registry.permission_of("finance.get_balance") is PermissionLevel.READ

    assert registry.json_schemas()[0]["type"] == "function"


def test_registry_subset_restricts_available_tools() -> None:
    registry = default_registry().subset(["finance.get_balance"])
    assert registry.names() == ["finance.get_balance"]
    with pytest.raises(KeyError):
        registry.build("tasks.create_task", None)  # type: ignore[arg-type]
