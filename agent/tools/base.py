"""Tool base class -- the controlled boundary between the LLM and the system.

Every agent action is a ``Tool`` with a name, description, a Pydantic input
schema, a required ``PermissionLevel``, validation, error handling, logging, and
a structured result. Tools call domain services -- never repositories or SQL
directly (spec RULES 2, 6).

Permission is enforced deterministically via ``agent.permissions`` before the
tool body runs (spec RULE 3).

Spec reference: sections 12, 13, 15, 36.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.logging import get_logger
from pydantic import BaseModel, ValidationError

from agent.permissions.levels import (
    PermissionLevel,
    enforce_permission,
)

logger = get_logger("chiro.tools")


class ToolError(Exception):
    """Raised when a tool cannot complete (invalid input or execution failure)."""


class Tool[InputT: BaseModel](ABC):
    """Abstract controlled capability.

    Subclasses set ``name``, ``description``, ``input_model`` and
    ``permission_level`` and implement ``_run``.
    """

    name: str
    description: str
    input_model: type[InputT]
    permission_level: PermissionLevel

    def validate_input(self, raw: dict[str, Any]) -> InputT:
        """Validate raw arguments against the tool's Pydantic input schema."""
        try:
            return self.input_model.model_validate(raw)
        except ValidationError as exc:
            raise ToolError(f"invalid arguments for tool '{self.name}': {exc}") from exc

    @abstractmethod
    async def _run(self, args: InputT) -> dict[str, Any]:
        """Execute the tool body. Return a compact, structured result."""
        raise NotImplementedError

    async def run(
        self,
        raw_args: dict[str, Any],
        *,
        granted: PermissionLevel,
        approved: bool = False,
    ) -> dict[str, Any]:
        """Validate input, enforce permissions deterministically, then execute.

        Returns a structured result dict. Permission is checked BEFORE the body
        runs, and never delegated to the LLM.
        """
        args = self.validate_input(raw_args)
        enforce_permission(
            required=self.permission_level,
            granted=granted,
            approved=approved,
        )
        logger.info(
            "tool.run",
            extra={"tool": self.name, "permission": self.permission_level.name},
        )
        return await self._run(args)
