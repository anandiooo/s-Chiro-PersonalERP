"""MEMORY UPDATE node: remember the turn, selectively (Phase 3/5).

Only turns worth remembering are stored -- a failed turn or a pure lookup adds
noise, and memory is for context, not for facts that already live in the ERP
(spec RULE 1).

With no memory store configured this node is a no-op.

Spec reference: sections 8, 11, 36 (RULE 1).
"""

from __future__ import annotations

from core.logging import get_logger

from agent.memory.base import MemoryType
from apps.agent.context import AgentContext
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.memory")


async def memory_update(state: AgentState, ctx: AgentContext) -> AgentState:
    """Persist a short summary of the turn when it is worth keeping."""
    if ctx.memory is None:
        return state

    if not _worth_remembering(state):
        return state

    summary = (
        f"User said: {state.user_input[:200]} | intent: {state.intent.value} | "
        f"outcome: {_outcome(state)}"
    )
    try:
        await ctx.memory.add(summary, MemoryType.CONVERSATION_SUMMARY)
    except Exception as exc:  # noqa: BLE001 - memory must never break a turn
        logger.warning("agent.memory.write_failed", extra={"error": str(exc)})
        state.add_error(f"memory write failed: {exc}")
    else:
        logger.info("agent.memory.updated", extra={"intent": state.intent.value})

    return state


def _worth_remembering(state: AgentState) -> bool:
    """Store state changes and failures; skip trivia."""
    return state.wrote_data or bool(state.errors)


def _outcome(state: AgentState) -> str:
    if state.errors:
        return f"failed ({state.errors[0][:80]})"
    tools = ", ".join(r.tool for r in state.tool_results if r.success)
    return f"ran {tools}" if tools else "no tool ran"
