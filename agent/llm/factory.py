"""LLM provider factory (Phase 3).

The rest of Chiro depends on ``LLMProvider`` and asks this factory for an
instance; swapping providers is a configuration change only (spec RULE 10).

``CHIRO_LLM_PROVIDER=none`` returns ``None``: the agent then runs its
deterministic path only (tools still execute, responses are templated). That
keeps Chiro usable with zero credentials and zero cost.

Spec reference: sections 10, 27, 36 (RULE 10).
"""

from __future__ import annotations

from core.config import Settings

from agent.llm.base import LLMProvider
from agent.llm.errors import LLMConfigurationError
from agent.llm.mock import MockLLMProvider
from agent.llm.openai_compat import OpenAICompatProvider

# Provider names that speak the OpenAI chat-completions shape.
_OPENAI_COMPATIBLE = {
    "openai",
    "openai_compat",
    "groq",
    "openrouter",
    "together",
    "deepseek",
    "ollama",
    "lmstudio",
    "local",
}


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    """Construct the configured provider, or ``None`` when disabled."""
    name = (settings.llm_provider or "none").strip().lower()

    if name in {"", "none", "disabled"}:
        return None
    if name == "mock":
        return MockLLMProvider(model=settings.llm_model or "mock")
    if name in _OPENAI_COMPATIBLE:
        return OpenAICompatProvider(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
            max_output_tokens=settings.llm_max_output_tokens,
        )
    raise LLMConfigurationError(
        f"unknown CHIRO_LLM_PROVIDER '{settings.llm_provider}' "
        f"(expected one of: none, mock, {', '.join(sorted(_OPENAI_COMPATIBLE))})"
    )
