"""Model routing (Phase 3).

Chiro is designed to run on free/cheap models, so the model is chosen per task
rather than globally: simple classification uses the cheap tier, and only
genuinely complex reasoning (the user asking for a recommendation that must
weigh several constraints) uses the strong tier when one is configured.

Routing is a deterministic function -- not an LLM decision (spec RULE 5).

Spec reference: sections 9, 10, 27 (cost control).
"""

from __future__ import annotations

import enum

from core.config import Settings


class ModelTier(enum.Enum):
    """How much model a task needs."""

    CHEAP = "cheap"
    STRONG = "strong"


def select_model(settings: Settings, tier: ModelTier) -> str:
    """Return the configured model name for ``tier``.

    Falls back to ``llm_model`` when no strong model is configured, so a
    single-model setup keeps working unchanged.
    """
    if tier is ModelTier.STRONG and settings.llm_model_strong:
        return settings.llm_model_strong
    return settings.llm_model


def tier_for_intent(intent: str) -> ModelTier:
    """Map an intent to the cheapest tier that can handle it.

    Anything that only needs a lookup phrased in natural language stays cheap;
    recommendation-style intents that reason over several data sources get the
    strong tier when available.
    """
    if intent in {"recommend", "plan_day", "review_week"}:
        return ModelTier.STRONG
    return ModelTier.CHEAP
