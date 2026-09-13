"""EXECUTE TOOL node: run the approved plan (Phase 3).

Each tool call is wrapped so that one failure never aborts the rest of the plan,
and every outcome -- success or failure -- is recorded in the state for the
VERIFY and RESPOND steps. Tools themselves enforce permissions again, so this
node cannot bypass the gate even if it tried.

Spec reference: sections 8, 12, 16.
"""

from __future__ import annotations

from time import perf_counter

from core.logging import get_logger

from agent.permissions.levels import PermissionDenied
from agent.planner.planner import PlannedCall
from agent.tools.base import ToolError
from apps.agent.context import AgentContext
from apps.agent.state import AgentState, ToolCallResult

logger = get_logger("chiro.agent.execute")


async def execute(
    state: AgentState, ctx: AgentContext, calls: list[PlannedCall] | None = None
) -> AgentState:
    """Execute ``calls`` (default: the whole approved plan)."""
    pending = state.planned_calls if calls is None else calls

    for call in pending:
        started = perf_counter()
        try:
            tool = ctx.registry.build(call.tool, ctx.session)
            result = await tool.run(
                call.arguments, granted=state.granted, approved=state.approved
            )
        except (ToolError, PermissionDenied) as exc:
            state.tool_results.append(
                ToolCallResult(
                    tool=call.tool,
                    arguments=call.arguments,
                    success=False,
                    error=str(exc),
                    duration_ms=_elapsed_ms(started),
                )
            )
            logger.warning("agent.tool.rejected", extra={"tool": call.tool, "error": str(exc)})
            continue
        except Exception as exc:  # noqa: BLE001 - isolate one tool's failure
            state.tool_results.append(
                ToolCallResult(
                    tool=call.tool,
                    arguments=call.arguments,
                    success=False,
                    error=f"unexpected error: {exc}",
                    duration_ms=_elapsed_ms(started),
                )
            )
            logger.exception("agent.tool.failed", extra={"tool": call.tool})
            continue

        state.tool_results.append(
            ToolCallResult(
                tool=call.tool,
                arguments=call.arguments,
                success=True,
                result=result,
                duration_ms=_elapsed_ms(started),
            )
        )
        logger.info(
            "agent.tool.executed",
            extra={"tool": call.tool, "duration_ms": _elapsed_ms(started)},
        )

    return state


def _elapsed_ms(started: float) -> int:
    return int((perf_counter() - started) * 1000)
