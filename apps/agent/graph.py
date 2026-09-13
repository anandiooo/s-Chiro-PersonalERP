"""Agent graph / runner (Phase 3).

Implements the flow from spec section 8 as an explicit pipeline:

    UNDERSTAND -> RETRIEVE CONTEXT -> DECIDE/PLAN -> CHECK PERMISSIONS
        -> EXECUTE -> VERIFY -> (RETRY once, if safe) -> RESPOND -> MEMORY UPDATE

Why an explicit pipeline rather than an imported graph engine: every node here is
an ordinary ``async (state, ctx) -> state`` function, which is exactly the
contract a LangGraph ``StateGraph`` node has. The orchestration is a dozen lines
of readable control flow, it has no extra dependency, and it is fully testable
without a model in the loop (spec RULE 12: prefer simple architecture that works).
Swapping the orchestrator later means wiring these same functions into a
``StateGraph``; no node changes.

Spec reference: sections 8, 15, 16, 36 (RULES 3, 5, 7, 12).
"""

from __future__ import annotations

from core.logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.base import LLMProvider
from agent.memory.base import MemoryStore
from agent.permissions.levels import PermissionLevel
from agent.planner.planner import PlannedCall
from agent.tools.registry import ToolRegistry, default_registry
from apps.agent.approvals import PendingApprovalStore
from apps.agent.context import AgentContext
from apps.agent.nodes.execute import execute
from apps.agent.nodes.memory import memory_update
from apps.agent.nodes.permissions import check_permissions
from apps.agent.nodes.plan import plan
from apps.agent.nodes.respond import respond
from apps.agent.nodes.retrieve import retrieve_context
from apps.agent.nodes.understand import understand
from apps.agent.nodes.verify import retryable_indices, verify
from apps.agent.state import AgentState

logger = get_logger("chiro.agent")


class AgentRunner:
    """Runs one agent turn against an ``AgentContext``.

    One runner per turn: it holds no state between turns, so concurrent requests
    cannot leak state into each other.
    """

    def __init__(self, context: AgentContext) -> None:
        self.context = context

    async def run(
        self,
        user_input: str,
        *,
        user_id: str | None = None,
        conversation_id: str | None = None,
        granted: PermissionLevel | None = None,
        approved: bool | None = None,
        state: AgentState | None = None,
    ) -> AgentState:
        """Execute the full pipeline and return the final state.

        ``granted``/``approved`` override the context defaults for this turn; they
        come from the caller (channel/permission policy), never from the model.
        """
        ctx = self.context
        turn = state or AgentState(user_input=user_input)
        turn.user_input = user_input
        turn.user_id = user_id or ctx.user_id
        turn.conversation_id = conversation_id or ctx.conversation_id
        turn.today = ctx.today
        turn.granted = ctx.granted if granted is None else granted
        turn.approved = ctx.approved if approved is None else approved

        await understand(turn, ctx)
        await retrieve_context(turn, ctx)
        await plan(turn, ctx)
        await check_permissions(turn, ctx)
        await execute(turn, ctx)
        await verify(turn, ctx)
        await self._recover(turn, ctx)
        await respond(turn, ctx)
        await memory_update(turn, ctx)

        logger.info(
            "agent.turn_complete",
            extra={
                "intent": turn.intent.value,
                "tools": turn.selected_tools,
                "errors": len(turn.errors),
            },
        )
        return turn

    async def _recover(self, state: AgentState, ctx: AgentContext) -> None:
        """Retry failed non-destructive calls, at most ``ctx.max_retries`` times."""
        attempts = 0
        while attempts < ctx.max_retries:
            indices = retryable_indices(state, ctx)
            if not indices:
                return
            attempts += 1
            calls = [
                PlannedCall(
                    tool=state.tool_results[index].tool,
                    arguments=state.tool_results[index].arguments,
                )
                for index in indices
            ]
            state.metadata.setdefault("retries", []).append([c.tool for c in calls])
            # Drop the superseded attempts so verification reflects the latest try.
            for index in sorted(indices, reverse=True):
                del state.tool_results[index]
            logger.info("agent.recover", extra={"tools": [c.tool for c in calls]})
            await execute(state, ctx, calls)
            await verify(state, ctx)


def build_context(
    session: AsyncSession,
    *,
    registry: ToolRegistry | None = None,
    llm: LLMProvider | None = None,
    memory: MemoryStore | None = None,
    approvals: PendingApprovalStore | None = None,
    granted: PermissionLevel = PermissionLevel.READ,
    approved: bool = False,
    user_id: str | None = None,
    conversation_id: str | None = None,
    source: str = "agent",
    max_retries: int = 1,
) -> AgentContext:
    """Convenience constructor for an ``AgentContext`` with sensible defaults."""
    return AgentContext(
        session=session,
        registry=registry or default_registry(),
        llm=llm,
        memory=memory,
        approvals=approvals,
        granted=granted,
        approved=approved,
        user_id=user_id,
        conversation_id=conversation_id,
        source=source,
        max_retries=max_retries,
    )
