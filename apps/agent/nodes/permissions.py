"""CHECK PERMISSIONS node: the deterministic safety gate (Phase 3).

This node is deliberately boring and LLM-free (spec RULE 3). Every planned call is
checked against the level the *caller* granted for this turn. Anything the caller
cannot authorise is moved to ``pending_approval`` -- it is not executed, and the
model has no say in the matter.

A call can also be held *after* passing the level check: an unusually large money
write needs a fresh confirmation of its own, even when the caller pre-approved the
turn (spec 35, Example 5). See ``agent.permissions.policy``.

When an approval store is present, the held calls are remembered for the
conversation so the user's next "ya" can execute them (see
``apps.agent.approvals``).

Spec reference: sections 8, 13, 35, 36 (RULES 3, 5).
"""

from __future__ import annotations

from core.logging import get_logger

from agent.permissions.levels import check_permission
from agent.permissions.policy import (
    CONFIRMED_FLAG,
    CONFIRMED_VALUE,
    requires_large_write_confirmation,
)
from agent.planner.planner import PlannedCall
from apps.agent.context import AgentContext
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.permissions")


def _hold(
    state: AgentState,
    call: PlannedCall,
    *,
    required: str,
    reason: str,
    large_write: bool = False,
) -> None:
    """Record a call that may not run this turn."""
    state.pending_approval.append(
        {
            "tool": call.tool,
            "arguments": call.arguments,
            "required": required,
            "reason": reason,
            "large_write": large_write,
        }
    )


async def check_permissions(state: AgentState, ctx: AgentContext) -> AgentState:
    """Filter ``planned_calls`` down to what is allowed, recording the rest."""
    threshold = ctx.settings.agent_large_write_threshold
    # A "ya" answering a previous "may I?" runs the held calls with this flag set.
    # Without it the large-write policy would hold them again and the user could
    # never actually confirm anything.
    already_confirmed = state.metadata.get(CONFIRMED_FLAG) == CONFIRMED_VALUE

    allowed: list[PlannedCall] = []
    for call in state.planned_calls:
        required = ctx.registry.permission_of(call.tool)
        decision = check_permission(
            required=required, granted=state.granted, approved=state.approved
        )
        if not decision.allowed:
            _hold(state, call, required=required.name, reason=decision.reason)
            logger.info(
                "agent.permission.denied",
                extra={"tool": call.tool, "required": required.name},
            )
            continue

        # The level check passed, but a large amount still needs its own explicit
        # confirmation: PRE-APPROVING A TURN IS NOT CONSENT TO THIS AMOUNT.
        if not already_confirmed and requires_large_write_confirmation(
            tool=call.tool, arguments=call.arguments, threshold=threshold
        ):
            _hold(
                state,
                call,
                required=required.name,
                reason="unusually large financial write requires confirmation",
                large_write=True,
            )
            logger.info(
                "agent.permission.large_write",
                extra={
                    "tool": call.tool,
                    "amount": str(call.arguments.get("amount")),
                    "threshold": str(threshold),
                },
            )
            continue

        allowed.append(call)

    state.planned_calls = allowed
    state.selected_tools = [call.tool for call in allowed]

    if ctx.approvals is not None:
        conversation = state.conversation_id or state.user_id
        ctx.approvals.remember(
            conversation,
            [
                PlannedCall(tool=item["tool"], arguments=item["arguments"])
                for item in state.pending_approval
            ],
        )

    return state
