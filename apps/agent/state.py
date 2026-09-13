"""Agent state (Phase 3).

Explicit, inspectable state for one agent turn -- exactly the concept spec
section 8 describes: user/conversation identity, messages, intent, retrieved
context, selected tools, tool results, plan, pending approvals, final response,
errors and metadata.

The state is a plain mutable dataclass rather than something hidden inside a
framework: it is the audit surface for a turn, it is trivially serializable for
the API response, and every node receives it and returns it (which is also the
shape a LangGraph ``StateGraph`` node expects, should the orchestrator be swapped
later -- see ``apps.agent.graph``).

Spec reference: sections 8, 14, 26.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from agent.llm.base import Message
from agent.permissions.levels import PermissionLevel
from agent.planner.intent import Intent
from agent.planner.planner import PlannedCall


@dataclass
class ToolCallResult:
    """The outcome of one executed tool call."""

    tool: str
    arguments: dict[str, Any]
    success: bool
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    verified: bool | None = None
    duration_ms: int | None = None


@dataclass
class AgentState:
    """Everything the agent knows and did during one turn."""

    # ---- Input ----
    user_input: str
    user_id: str | None = None
    conversation_id: str | None = None
    messages: list[Message] = field(default_factory=list)

    # ---- Understanding ----
    intent: Intent = Intent.UNKNOWN
    intent_confidence: float = 0.0
    intent_evidence: list[str] = field(default_factory=list)
    retrieved_context: list[str] = field(default_factory=list)

    # ---- Planning ----
    plan: list[str] = field(default_factory=list)
    planned_calls: list[PlannedCall] = field(default_factory=list)
    selected_tools: list[str] = field(default_factory=list)
    clarification: str | None = None

    # ---- Execution ----
    tool_results: list[ToolCallResult] = field(default_factory=list)
    pending_approval: list[dict[str, Any]] = field(default_factory=list)

    # ---- Output ----
    final_response: str | None = None
    errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    # ---- Turn-level policy (set by the caller, never by the LLM) ----
    granted: PermissionLevel = PermissionLevel.READ
    approved: bool = False
    today: date = field(default_factory=date.today)
    available_minutes: int | None = None

    # ---- Derived helpers ----
    @property
    def any_tool_failed(self) -> bool:
        return any(not r.success for r in self.tool_results)

    @property
    def wrote_data(self) -> bool:
        """True when at least one successful tool call changed state."""
        return any(r.success for r in self.tool_results)

    def add_error(self, message: str) -> None:
        self.errors.append(message)

    def to_summary(self) -> dict[str, Any]:
        """Compact, JSON-serializable turn summary (used for the API response)."""
        return {
            "intent": self.intent.value,
            "intent_confidence": self.intent_confidence,
            "plan": list(self.plan),
            "selected_tools": list(self.selected_tools),
            "tool_results": [
                {
                    "tool": r.tool,
                    "success": r.success,
                    "verified": r.verified,
                    "error": r.error,
                }
                for r in self.tool_results
            ],
            "pending_approval": list(self.pending_approval),
            "errors": list(self.errors),
            "response": self.final_response,
            "metadata": dict(self.metadata),
        }
