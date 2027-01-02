
"""Agent graph / runner (Phase 3).

Orchestrates a single agent turn through an explicit, sequential pipeline:

    UNDERSTAND
        -> RETRIEVE CONTEXT
        -> DECIDE / PLAN
        -> CHECK PERMISSIONS
        -> EXECUTE
        -> VERIFY
        -> RECOVER (bounded retries for eligible failures)
        -> RESPOND
        -> MEMORY UPDATE

Architecture:
    - Each node is an independently testable async state transition.
    - AgentRunner owns orchestration, not individual node implementations.
    - AgentContext provides turn-scoped dependencies and execution policy.
    - AgentState carries the mutable state shared across pipeline stages.
    - Recovery delegates retry eligibility to the verification subsystem.

Design rationale:
    The orchestration remains explicit rather than introducing a graph-engine
    dependency. The node contract is compatible in shape with a LangGraph
    StateGraph node, allowing future orchestration changes without requiring
    node-level rewrites, subject to adapter and state-schema compatibility.

Behavioral contract:
    - Pipeline stages execute in their existing order.
    - Caller-provided overrides take precedence over context defaults.
    - Retries are bounded by ctx.max_retries and delegated to retryable_indices.
    - Superseded tool results are removed before retry execution.
    - The final state is returned after response generation and memory update.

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
    """Coordinate the execution of one agent turn.

    The runner is intentionally stateless across turns. All turn-specific
    information is held in AgentState, while shared dependencies and execution
    policy are supplied through AgentContext.

    This separation keeps orchestration independently testable and prevents
    the runner itself from retaining mutable turn state across requests.
    """

    def __init__(self, context: AgentContext) -> None:
        """Initialize the runner with its execution context."""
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
        """Execute the agent pipeline and return its final state.

        Execution proceeds through understanding, context retrieval, planning,
        authorization, tool execution, verification, recovery, response
        generation, and memory update.

        Args:
            user_input: The current user message.
            user_id: Optional user identifier overriding the context default.
            conversation_id: Optional conversation identifier overriding the
                context default.
            granted: Optional permission-level override for this turn.
            approved: Optional approval-state override for this turn.
            state: Optional existing state to continue from.

        Returns:
            The AgentState after the complete pipeline has executed.

        Notes:
            Permission and approval overrides are supplied by the caller.
            They are not derived from model-generated output.
        """
        ctx = self.context
        turn = state or AgentState(user_input=user_input)

        # Resolve turn identity and execution policy.
        turn.user_input = user_input
        turn.user_id = user_id or ctx.user_id
        turn.conversation_id = conversation_id or ctx.conversation_id
        turn.today = ctx.today
        turn.granted = ctx.granted if granted is None else granted
        turn.approved = ctx.approved if approved is None else approved

        # Execute the deterministic orchestration sequence.
        await understand(turn, ctx)
        await retrieve_context(turn, ctx)
        await plan(turn, ctx)
        await check_permissions(turn, ctx)
        await execute(turn, ctx)
        await verify(turn, ctx)

        # Attempt bounded recovery for eligible tool failures.
        await self._recover(turn, ctx)

        # Finalize the user-facing response and persist memory updates.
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

    async def _recover(
        self,
        state: AgentState,
        ctx: AgentContext,
    ) -> None:
        """Retry eligible failed tool calls within the configured retry budget.

        Retry eligibility is determined by retryable_indices, keeping recovery
        policy centralized in the verification subsystem.

        Each retry reconstructs PlannedCall objects from the original tool
        results, removes the superseded results, executes the eligible calls,
        and verifies the updated state.

        The method stops when no retryable calls remain or the retry budget
        has been exhausted.
        """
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

            # Record the retry attempt for later diagnostics.
            state.metadata.setdefault("retries", []).append(
                [call.tool for call in calls]
            )

            # Remove superseded results before executing replacement attempts.
            for index in sorted(indices, reverse=True):
                del state.tool_results[index]

            logger.info(
                "agent.recover",
                extra={"tools": [call.tool for call in calls]},
            )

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
    """Construct an AgentContext with the default dependency configuration.

    Explicitly supplied dependencies take precedence over their defaults.
    The resulting context centralizes database access, tool registration,
    model and memory providers, approval handling, identity, permissions,
    and retry configuration for a single agent execution environment.
    """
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
