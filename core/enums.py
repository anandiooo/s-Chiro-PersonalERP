"""Cross-cutting enums shared by more than one domain.

``Priority`` is used by both Projects and Tasks; keeping it here avoids a
domain-to-domain import (spec section 6: domains stay layered, and shared
concepts live in ``core``).

The numeric weights are deliberate: ranking must be deterministic and done in
code, never left to the LLM (spec RULES 5, 24).

Spec reference: sections 7.2, 7.3, 36.
"""

from __future__ import annotations

import enum


class Priority(enum.StrEnum):
    """Importance of a project or task (ascending weight)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Deterministic ordering weight -- higher means more important.
_PRIORITY_WEIGHT: dict[Priority, int] = {
    Priority.LOW: 1,
    Priority.MEDIUM: 2,
    Priority.HIGH: 3,
    Priority.CRITICAL: 4,
}


def priority_weight(priority: Priority) -> int:
    """Return the deterministic sort weight for a priority."""
    return _PRIORITY_WEIGHT[priority]
