"""DECIDE + PLAN node: intent -> concrete tool calls (Phase 3).

Planning is deterministic (``agent.planner.planner``). This node's only extra job
is to gather the small read-only facts the planner needs to resolve references --
the user's accounts and courses -- and only for the intents that need them, so a
"task apa minggu ini?" turn costs zero extra queries.

Spec reference: sections 8, 9, 36 (RULE 5).
"""

from __future__ import annotations

import uuid

from core.logging import get_logger
from domains.education.models import GradeComponentKind
from domains.education.repository import (
    AssignmentRepository,
    CourseRepository,
    ExamRepository,
)
from domains.finance.repository import AccountRepository

from agent.planner.extraction import is_affirmation, is_denial
from agent.planner.intent import Intent, IntentMatch
from agent.planner.planner import ComponentRef, PlannerFacts, build_plan
from apps.agent.context import AgentContext
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.plan")

_FINANCE_INTENTS = {
    Intent.LOG_EXPENSE,
    Intent.LOG_INCOME,
    Intent.TRANSFER,
    Intent.GET_BALANCE,
}


async def plan(state: AgentState, ctx: AgentContext) -> AgentState:
    """Turn the classified intent into an ordered plan of tool calls."""
    facts = await _gather_facts(state, ctx)
    plan = build_plan(
        IntentMatch(
            intent=state.intent,
            confidence=state.intent_confidence,
            matched=state.intent_evidence,
        ),
        state.user_input,
        facts,
    )

    state.planned_calls = list(plan.calls)
    state.plan = [call.tool for call in plan.calls]
    state.clarification = plan.clarification
    state.metadata.update(plan.notes)

    if "available_minutes" in plan.notes:
        state.available_minutes = plan.notes["available_minutes"]

    _resolve_pending_approval(state, ctx)

    logger.info(
        "agent.plan",
        extra={
            "intent": state.intent.value,
            "plan": state.plan,
            "clarification": bool(plan.clarification),
            "approved": state.approved,
        },
    )
    return state


def _resolve_pending_approval(state: AgentState, ctx: AgentContext) -> None:
    """Answer a previous "may I?" with this turn's reply.

    A chat turn is not an approval (spec 13), so an EXECUTE action is held and the
    user is asked. This is the other half of that exchange: if the user answers
    "ya", the held action runs with approval; if they answer "tidak", it is
    dropped. Without this, a channel could ask for confirmation but never accept
    it.

    The acknowledgement must be the whole message. "ya, catat makan 35 ribu" would
    be planned as a fresh action instead -- which is correct, because it names a
    new instruction rather than approving the old one.
    """
    store = ctx.approvals
    if store is None:
        return
    conversation = state.conversation_id or state.user_id

    if is_denial(state.user_input):
        dropped = store.take(conversation)
        if dropped:
            state.planned_calls = []
            state.plan = []
            state.clarification = None
            state.metadata["approval_decision"] = "denied"
            state.metadata["approval_tools"] = [call.tool for call in dropped]
            logger.info(
                "agent.approval.denied",
                extra={"tools": list(state.metadata["approval_tools"])},
            )
        return

    if not is_affirmation(state.user_input):
        return

    pending = store.take(conversation)
    if not pending:
        return

    state.planned_calls = list(pending)
    state.plan = [call.tool for call in pending]
    state.clarification = None
    state.approved = True
    state.metadata["approval_decision"] = "approved"
    state.metadata["approval_tools"] = [call.tool for call in pending]
    logger.info(
        "agent.approval.granted", extra={"tools": [call.tool for call in pending]}
    )


async def _gather_facts(state: AgentState, ctx: AgentContext) -> PlannerFacts:
    """Fetch only the references the planner may need for this intent."""
    accounts: tuple[tuple[uuid.UUID, str], ...] = ()
    if state.intent in _FINANCE_INTENTS:
        account_rows = await AccountRepository(ctx.session).list(limit=50)
        accounts = tuple(
            (account.id, account.name) for account in account_rows if account.active
        )

    courses: tuple[tuple[uuid.UUID, str, str], ...] = ()
    components: tuple[ComponentRef, ...] = ()
    if state.intent in {Intent.GRADE_PROJECTION, Intent.RECORD_GRADE}:
        course_rows = await CourseRepository(ctx.session).list(limit=50)
        courses = tuple((course.id, course.code, course.name) for course in course_rows)

    if state.intent is Intent.RECORD_GRADE:
        # Which component a score belongs to can only be resolved from the
        # components themselves, so they are read here rather than inside the
        # planner -- the planner stays pure and receives them as facts.
        components = tuple(
            (a.id, GradeComponentKind.ASSIGNMENT.value, course_id, code, a.title)
            for a, course_id, code in await AssignmentRepository(
                ctx.session
            ).list_with_course()
        ) + tuple(
            (e.id, GradeComponentKind.EXAM.value, course_id, code, e.title)
            for e, course_id, code in await ExamRepository(ctx.session).list_with_course()
        )

    return PlannerFacts(
        accounts=accounts, courses=courses, components=components, today=ctx.today
    )
