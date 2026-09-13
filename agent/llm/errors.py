"""Error types for the LLM layer (Phase 3).

Kept separate from the provider contract in ``agent.llm.base`` so
implementations can raise a shared error type without importing each other.

Spec reference: sections 10, 16.
"""

from __future__ import annotations


class LLMError(Exception):
    """Base error for any LLM provider failure."""


class LLMConfigurationError(LLMError):
    """The provider is misconfigured (unknown name, missing key/model)."""


class LLMUnavailableError(LLMError):
    """The provider could not be reached, or timed out."""


class LLMResponseError(LLMError):
    """The provider responded, but the payload was malformed."""


class LLMRateLimitError(LLMUnavailableError):
    """The provider rate-limited the request (retry with backoff, carefully)."""
