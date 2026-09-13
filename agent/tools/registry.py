"""Tool registry (Phase 3).

The registry is the single place that knows which capabilities the agent has. It
maps a tool *name* to a factory that builds that tool for a given session, and
exposes a compact manifest (name + description + permission + input schema) for
prompting and for structured tool calling.

Keeping the registry here -- rather than letting the agent import every tool
module -- means adding a capability is one registration line, and the agent can
be handed a restricted subset in tests.

Spec reference: sections 12, 13, 36 (RULES 3, 6).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from agent.permissions.levels import PermissionLevel
from agent.tools.base import Tool

ToolFactory = Callable[[AsyncSession], Tool[Any]]


class ToolNotFoundError(KeyError):
    """Raised when a tool name is not registered."""


class ToolRegistry:
    """Registry of available agent tools."""

    def __init__(self) -> None:
        self._factories: dict[str, ToolFactory] = {}
        self._manifest: dict[str, dict[str, Any]] = {}

    def register(
        self,
        name: str,
        factory: ToolFactory,
        *,
        description: str,
        permission: PermissionLevel,
        input_model: type[BaseModel],
    ) -> None:
        """Register a tool under ``name``."""
        if name in self._factories:
            raise ValueError(f"tool already registered: {name}")
        self._factories[name] = factory
        self._manifest[name] = {
            "name": name,
            "description": description,
            "permission": permission.name,
            "input_model": input_model,
        }

    def names(self) -> list[str]:
        """All registered tool names, sorted for deterministic prompts."""
        return sorted(self._factories)

    def permission_of(self, name: str) -> PermissionLevel:
        """The permission level a tool requires."""
        return PermissionLevel[self._manifest[name]["permission"]]

    def build(self, name: str, session: AsyncSession) -> Tool[Any]:
        """Instantiate a registered tool bound to ``session``."""
        try:
            factory = self._factories[name]
        except KeyError as exc:
            raise ToolNotFoundError(name) from exc
        return factory(session)

    def manifest(self) -> list[dict[str, Any]]:
        """Compact manifest for prompts (spec 9: keep prompts small)."""
        return [
            {
                "name": name,
                "description": self._manifest[name]["description"],
                "permission": self._manifest[name]["permission"],
            }
            for name in self.names()
        ]

    def json_schemas(self) -> list[dict[str, Any]]:
        """OpenAI-style function schemas, for providers that support tool calls."""
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": self._manifest[name]["description"],
                    "parameters": self._manifest[name]["input_model"].model_json_schema(),
                },
            }
            for name in self.names()
        ]

    def subset(self, names: list[str]) -> ToolRegistry:
        """Return a new registry containing only ``names`` (used in tests)."""
        allowed = set(names)
        unknown = allowed - set(self._factories)
        if unknown:
            raise ToolNotFoundError(", ".join(sorted(unknown)))
        registry = ToolRegistry()
        for name in sorted(allowed):
            registry._factories[name] = self._factories[name]
            registry._manifest[name] = self._manifest[name]
        return registry


def _tool_factory(tool_cls: Any) -> ToolFactory:
    """Build a bound factory for a tool class.

    A named function rather than a lambda so the return type is explicit and
    checkable -- every tool in the codebase takes ``(session, *, source)``.
    """

    def build(session: AsyncSession) -> Tool[Any]:
        return tool_cls(session, source="agent")

    return build


def default_registry() -> ToolRegistry:
    """The full tool set available to the Chiro agent.

    Every entry is an explicit factory so the wiring stays greppable and typed.
    """
    from agent.tools.assets.tools import (
        AddAssetTool,
        DeleteAssetTool,
        GetAssetTool,
        ListAssetsTool,
        UpdateAssetTool,
    )
    from agent.tools.education.tools import (
        CreateAssignmentTool,
        CreateCourseTool,
        CreateExamTool,
        GetCourseTool,
        GetUpcomingDeadlinesTool,
        GradeProjectionTool,
        ListAssignmentsTool,
        ListCoursesTool,
        RecordGradeTool,
    )
    from agent.tools.finance.tools import (
        CreateExpenseTool,
        CreateIncomeTool,
        CreateTransferTool,
        DetectSpendingAnomaliesTool,
        GetBalanceTool,
        GetMonthlySummaryTool,
        GetSpendingByCategoryTool,
        ListTransactionsTool,
    )
    from agent.tools.inventory.tools import (
        AddInventoryTool,
        ListInventoryTool,
        LowStockItemsTool,
        RemoveInventoryTool,
        UpdateQuantityTool,
    )
    from agent.tools.projects.tools import (
        ArchiveProjectTool,
        CreateMilestoneTool,
        CreateProjectTool,
        GetProjectTool,
        ListProjectsTool,
        UpdateProjectProgressTool,
        UpdateProjectTool,
    )
    from agent.tools.tasks.tools import (
        CompleteTaskTool,
        CreateTaskTool,
        DeleteTaskTool,
        GetOverdueTasksTool,
        GetUpcomingTasksTool,
        ListTasksTool,
        UpdateTaskTool,
    )

    registry = ToolRegistry()

    def add(tool_cls: Any) -> None:
        registry.register(
            tool_cls.name,
            _tool_factory(tool_cls),
            description=tool_cls.description,
            permission=tool_cls.permission_level,
            input_model=tool_cls.input_model,
        )

    # Finance
    add(CreateExpenseTool)
    add(CreateIncomeTool)
    add(CreateTransferTool)
    add(GetBalanceTool)
    add(GetMonthlySummaryTool)
    add(GetSpendingByCategoryTool)
    add(ListTransactionsTool)
    add(DetectSpendingAnomaliesTool)
    # Tasks
    add(CreateTaskTool)
    add(ListTasksTool)
    add(UpdateTaskTool)
    add(CompleteTaskTool)
    add(DeleteTaskTool)
    add(GetOverdueTasksTool)
    add(GetUpcomingTasksTool)
    # Projects
    add(CreateProjectTool)
    add(ListProjectsTool)
    add(GetProjectTool)
    add(UpdateProjectTool)
    add(ArchiveProjectTool)
    add(CreateMilestoneTool)
    add(UpdateProjectProgressTool)
    # Education
    add(CreateCourseTool)
    add(ListCoursesTool)
    add(GetCourseTool)
    add(CreateAssignmentTool)
    add(CreateExamTool)
    add(ListAssignmentsTool)
    add(GetUpcomingDeadlinesTool)
    add(RecordGradeTool)
    add(GradeProjectionTool)
    # Assets
    add(AddAssetTool)
    add(ListAssetsTool)
    add(GetAssetTool)
    add(UpdateAssetTool)
    add(DeleteAssetTool)
    # Inventory
    add(AddInventoryTool)
    add(ListInventoryTool)
    add(RemoveInventoryTool)
    add(UpdateQuantityTool)
    add(LowStockItemsTool)

    return registry
