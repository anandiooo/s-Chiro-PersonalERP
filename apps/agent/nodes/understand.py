"""UNDERSTAND node: classify what the user is asking for (Phase 3).

Deterministic rules first (free, instant); the LLM is consulted only when no rule
matches and a provider is configured (spec section 9: "use small/cheap models for
simple classification", and only when necessary).

Spec reference: sections 8, 9, 34.
"""

from __future__ import annotations

from core.logging import get_logger

from agent.llm.errors import LLMError
from agent.planner.intent import IntentMatch, all_intent_values, classify_intent, intent_from_value
from apps.agent.context import AgentContext
from apps.agent.prompts.system import build_classify_messages
from apps.agent.state import AgentState

logger = get_logger("chiro.agent.understand")


async def understand(state: AgentState, ctx: AgentContext) -> AgentState:
    """Set ``intent``, ``intent_confidence`` and the supporting evidence."""
    match = classify_intent(state.user_input)

    if match.intent.value == "unknown" and ctx.llm is not None:
        fallback = await _classify_with_llm(state.user_input, ctx)
        if fallback is not None:
            match = fallback

    state.intent = match.intent
    state.intent_confidence = match.confidence
    state.intent_evidence = match.matched
    logger.info(
        "agent.understand",
        extra={
            "intent": match.intent.value,
            "confidence": match.confidence,
            "matched": match.matched,
        },
    )
    return state


async def _classify_with_llm(text: str, ctx: AgentContext) -> IntentMatch | None:
    """One cheap classification call; never fatal if the provider misbehaves."""
    assert ctx.llm is not None  # guarded by the caller
    try:
        completion = await ctx.llm.chat(
            build_classify_messages(text, all_intent_values()),
            model=ctx.settings.llm_model or None,
        )
    except LLMError as exc:
        logger.warning("agent.classify.llm_failed", extra={"error": str(exc)})
        return None

    parsed = intent_from_value(completion.text)
    if parsed.value == "unknown":
        return None
    return IntentMatch(intent=parsed, confidence=0.5, matched=["llm"])
