"""RESPOND node: turn state into a reply the user can act on (Phase 3).

Order of preference:

1. a deterministic template (free, exact, always available);
2. if a provider is configured AND there is something to say, let the model phrase
   the same structured data more naturally.

The model is handed only the compact tool results and is instructed to invent
nothing; if the call fails, the deterministic answer is used. The user therefore
always receives a factual reply (spec 34), and the token budget stays small
(spec 9).

Spec reference: sections 8, 9, 15, 34, 35.
"""

from __future__ import annotations

from typing import Any

from core.logging import get_logger

from agent.llm.errors import LLMError
from apps.agent.context import AgentContext
from apps.agent.prompts.formatting import deterministic_response
from apps.agent.prompts.system import build_respond_messages
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.respond")


def _serializable_results(state: AgentState) -> list[dict[str, Any]]:
    """Compact, JSON-safe view of this turn's tool results."""
    return [
        {
            "tool": record.tool,
            "success": record.success,
            "verified": record.verified,
            "result": record.result,
            "error": record.error,
        }
        for record in state.tool_results
    ]


async def respond(state: AgentState, ctx: AgentContext) -> AgentState:
    """Set ``final_response`` using the deterministic answer and/or the LLM."""
    results = _serializable_results(state)
    fallback = deterministic_response(
        tool_results=results,
        clarification=state.clarification,
        pending_approval=state.pending_approval,
    )

    # Pure clarification / approval turns need no model call at all.
    if ctx.llm is None or not state.tool_results:
        state.final_response = fallback
        return state

    try:
        completion = await ctx.llm.chat(
            build_respond_messages(
                state.user_input,
                tool_results=results,
                clarification=state.clarification,
            ),
            model=_model_for(state, ctx),
        )
    except LLMError as exc:
        logger.warning("agent.respond.llm_failed", extra={"error": str(exc)})
        state.metadata["llm_error"] = str(exc)
        state.final_response = fallback
        return state

    text = (completion.text or "").strip()
    state.metadata["llm_model"] = completion.model
    state.metadata["llm_prompt_tokens"] = completion.prompt_tokens
    state.metadata["llm_completion_tokens"] = completion.completion_tokens
    state.final_response = text or fallback
    return state


def _model_for(state: AgentState, ctx: AgentContext) -> str | None:
    """Route recommendation-style turns to the strong model when configured."""
    from agent.llm.routing import ModelTier, select_model, tier_for_intent

    tier = tier_for_intent(state.intent.value)
    model = select_model(ctx.settings, tier)
    if not model:
        return None
    return model if tier is ModelTier.STRONG else None
