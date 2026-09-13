"""Agent runtime context (Phase 3).

Bundles everything a node needs that is NOT part of the conversation state: the
database session, the tool registry, the optional LLM provider, the optional
memory store, and the permission/approval policy for this turn.

Keeping this separate from ``AgentState`` matters for testability: tests can run
the whole pipeline with an in-memory session, a subset registry and no LLM.

Spec reference: sections 8, 12, 13, 26.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from core.config import Settings, get_settings
from sqlalchemy.ext.asyncio import AsyncSession

from agent.llm.base import LLMProvider
from agent.memory.base import MemoryStore
from agent.permissions.levels import PermissionLevel
from agent.tools.registry import ToolRegistry
from apps.agent.approvals import PendingApprovalStore


@dataclass
class AgentContext:
    """Per-turn dependencies for the agent pipeline."""

    session: AsyncSession
    registry: ToolRegistry
    llm: LLMProvider | None = None
    memory: MemoryStore | None = None
    # Remembers actions awaiting approval so a follow-up "ya" can execute them.
    approvals: PendingApprovalStore | None = None
    # The capability the caller grants for this turn. EXECUTE actions additionally
    # require ``approved=True``; both come from the caller, never from the model.
    granted: PermissionLevel = PermissionLevel.READ
    approved: bool = False
    source: str = "agent"
    user_id: str | None = None
    conversation_id: str | None = None
    today: date = field(default_factory=date.today)
    settings: Settings = field(default_factory=get_settings)
    # Bounded recovery: how many times a failed (non-destructive) tool call may
    # be retried within a turn (spec 16: retry carefully).
    max_retries: int = 1
