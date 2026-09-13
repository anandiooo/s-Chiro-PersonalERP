"""VERIFY node: confirm tool execution actually did what it claimed (Phase 3).

Spec section 15 is explicit: never assume a tool succeeded. Two independent
checks run here:

1. the tool must report ``success`` (its own post-write verification already
   re-read the row from the database -- see the domain services);
2. a state-changing call must return an identifier for the thing it created or
   changed. A "write" that returns no id is treated as unverified even if it
   claimed success.

Unverified destructive actions (``AUTONOMOUS``) are never retried.

Spec reference: sections 8, 15, 16.
"""

from __future__ import annotations

from typing import Any

from core.logging import get_logger

from agent.permissions.levels import PermissionLevel
from apps.agent.context import AgentContext
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.verify")

# Result keys that identify the entity a write acted on.
_ID_KEYS = (
    "transaction_id",
    "task_id",
    "project_id",
    "milestone_id",
    "item_id",
    "asset_id",
    "component_id",
    "id",
)


def _identifies_entity(result: dict[str, Any]) -> bool:
    return any(result.get(key) for key in _ID_KEYS)


async def verify(state: AgentState, ctx: AgentContext) -> AgentState:
    """Set ``verified`` on every tool result and flag questionable ones."""
    for record in state.tool_results:
        if record.verified is not None:
            continue  # already checked (e.g. after a retry pass)

        if not record.success:
            record.verified = False
            continue

        if not record.result.get("success", False):
            record.verified = False
            state.add_error(f"{record.tool} reported success=false")
            continue

        required = ctx.registry.permission_of(record.tool)
        if required >= PermissionLevel.EXECUTE and not _identifies_entity(record.result):
            record.verified = False
            state.add_error(
                f"{record.tool} returned success but no entity id -- unverified"
            )
            logger.warning("agent.verify.no_entity_id", extra={"tool": record.tool})
            continue

        record.verified = True

    return state


def retryable_indices(state: AgentState, ctx: AgentContext) -> list[int]:
    """Indices of failed tool results that may safely be retried.

    Destructive calls (``AUTONOMOUS``) are excluded: retrying a delete is exactly
    the "do not blindly retry destructive operations" case from spec section 16.
    """
    return [
        index
        for index, record in enumerate(state.tool_results)
        if record.verified is False
        and ctx.registry.permission_of(record.tool) < PermissionLevel.AUTONOMOUS
    ]


def needs_recovery(state: AgentState, ctx: AgentContext) -> bool:
    """True when a retry pass is both useful and safe."""
    return bool(retryable_indices(state, ctx))
