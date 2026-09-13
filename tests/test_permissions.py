"""Unit tests for the deterministic, LLM-independent permission checker."""

from __future__ import annotations

import pytest

from agent.permissions.levels import (
    PermissionDenied,
    PermissionLevel,
    check_permission,
    enforce_permission,
)


def test_read_allowed_when_granted_read() -> None:
    decision = check_permission(
        required=PermissionLevel.READ, granted=PermissionLevel.READ
    )
    assert decision.allowed is True


def test_insufficient_level_denied() -> None:
    decision = check_permission(
        required=PermissionLevel.EXECUTE, granted=PermissionLevel.READ
    )
    assert decision.allowed is False
    assert "insufficient permission" in decision.reason


def test_execute_requires_approval() -> None:
    decision = check_permission(
        required=PermissionLevel.EXECUTE,
        granted=PermissionLevel.EXECUTE,
        approved=False,
    )
    assert decision.allowed is False
    assert "requires explicit approval" in decision.reason


def test_execute_allowed_with_approval() -> None:
    decision = check_permission(
        required=PermissionLevel.EXECUTE,
        granted=PermissionLevel.EXECUTE,
        approved=True,
    )
    assert decision.allowed is True


def test_enforce_raises_on_denied() -> None:
    with pytest.raises(PermissionDenied):
        enforce_permission(
            required=PermissionLevel.EXECUTE, granted=PermissionLevel.READ
        )


def test_enforce_passes_when_allowed() -> None:
    # Should not raise.
    enforce_permission(required=PermissionLevel.READ, granted=PermissionLevel.AUTONOMOUS)
