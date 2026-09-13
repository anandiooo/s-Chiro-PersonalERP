"""RETRIEVE CONTEXT node: selectively pull relevant memory (Phase 3/5).

Memory is contextual, never authoritative for ERP facts (spec RULE 1). Retrieval
is selective: a handful of relevant memories, not the whole store (spec section
11). With no memory store configured this node is a no-op.

Spec reference: sections 8, 11, 36 (RULE 1).
"""

from __future__ import annotations

from core.logging import get_logger

from apps.agent.context import AgentContext
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.retrieve")

MAX_CONTEXT_ITEMS = 3


async def retrieve_context(state: AgentState, ctx: AgentContext) -> AgentState:
    """Populate ``retrieved_context`` from the memory store, if there is one."""
    if ctx.memory is None:
        return state

    try:
        items = await ctx.memory.search(state.user_input, limit=MAX_CONTEXT_ITEMS)
    except Exception as exc:  # noqa: BLE001 - memory must never break a turn
        logger.warning("agent.retrieve.failed", extra={"error": str(exc)})
        state.add_error(f"memory retrieval failed: {exc}")
        return state

    state.retrieved_context = [item.content for item in items]
    if state.retrieved_context:
        logger.info("agent.retrieve", extra={"count": len(state.retrieved_context)})
    return state
