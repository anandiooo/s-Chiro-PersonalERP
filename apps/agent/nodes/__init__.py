"""Agent pipeline nodes (Phase 3).

Each node is an async function ``(AgentState, AgentContext) -> AgentState`` with a
single responsibility. They compose into the flow described in spec section 8:

    understand -> retrieve -> plan -> permissions -> execute -> verify -> respond
                                                              \\-> memory update

Because every node has that exact signature, the same functions can be dropped
into a LangGraph ``StateGraph`` unchanged -- see ``apps.agent.graph``.
"""

from apps.agent.nodes.execute import execute
from apps.agent.nodes.memory import memory_update
from apps.agent.nodes.permissions import check_permissions
from apps.agent.nodes.plan import plan
from apps.agent.nodes.respond import respond
from apps.agent.nodes.retrieve import retrieve_context
from apps.agent.nodes.understand import understand
from apps.agent.nodes.verify import needs_recovery, retryable_indices, verify

__all__ = [
    "check_permissions",
    "execute",
    "memory_update",
    "needs_recovery",
    "plan",
    "respond",
    "retrieve_context",
    "retryable_indices",
    "understand",
    "verify",
]
