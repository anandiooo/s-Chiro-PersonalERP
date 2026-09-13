"""Permission levels and a deterministic permission checker (Phase 0/3).

The checker is plain, deterministic code and is intentionally independent of the
LLM (spec RULE 3). It decides whether an action at a given required level may
proceed, given the caller's granted level and whether explicit approval was
provided for approval-gated actions.

Levels (ascending capability):
    READ       - read-only queries (balance, tasks, projects, memory search).
    DRAFT       - prepare a change without committing it.
    EXECUTE     - state-changing action; requires explicit approval.
    AUTONOMOUS  - highest; reserved, still approval-gated for high-risk actions.

Spec reference: sections 13, 36 (RULE 3).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class PermissionLevel(IntEnum):
    """Ordered permission levels (higher int = more capability)."""

    READ = 0
    DRAFT = 1
    EXECUTE = 2
    AUTONOMOUS = 3


# Levels at or above this require explicit user approval before executing.
_APPROVAL_REQUIRED_AT_OR_ABOVE = PermissionLevel.EXECUTE


class PermissionDenied(Exception):
    """Raised when a permission check fails."""


@dataclass(frozen=True)
class PermissionDecision:
    """Result of a permission check."""

    allowed: bool
    reason: str


def check_permission(
    *,
    required: PermissionLevel,
    granted: PermissionLevel,
    approved: bool = False,
) -> PermissionDecision:
    """Deterministically decide whether an action may proceed.

    Rules:
    1. The granted level must be >= the required level.
    2. Actions at EXECUTE or above additionally require ``approved=True``.

    This function contains no LLM calls and no randomness.
    """
    if granted < required:
        return PermissionDecision(
            allowed=False,
            reason=(
                f"insufficient permission: requires {required.name}, "
                f"granted {granted.name}"
            ),
        )
    if required >= _APPROVAL_REQUIRED_AT_OR_ABOVE and not approved:
        return PermissionDecision(
            allowed=False,
            reason=f"{required.name} action requires explicit approval",
        )
    return PermissionDecision(allowed=True, reason="allowed")


def enforce_permission(
    *,
    required: PermissionLevel,
    granted: PermissionLevel,
    approved: bool = False,
) -> None:
    """Raise ``PermissionDenied`` unless the action is allowed."""
    decision = check_permission(required=required, granted=granted, approved=approved)
    if not decision.allowed:
        raise PermissionDenied(decision.reason)
