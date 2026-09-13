"""Import-smoke test: the full-roadmap package skeleton must import cleanly.

Guards against syntax/import errors across every scaffolded package, including
the not-yet-implemented stubs.
"""

from __future__ import annotations

import importlib

import pytest

PACKAGES = [
    # apps
    "apps",
    "apps.api",
    "apps.api.main",
    "apps.agent",
    "apps.agent.context",
    "apps.agent.graph",
    "apps.agent.router",
    "apps.agent.state",
    "apps.agent.nodes",
    "apps.agent.prompts",
    "apps.agent.prompts.formatting",
    "apps.agent.prompts.system",
    # core
    "core",
    "core.audit",
    "core.config",
    "core.enums",
    "core.logging",
    # domains
    "domains",
    "domains.assets",
    "domains.documents",
    "domains.education",
    "domains.finance",
    "domains.inventory",
    "domains.projects",
    "domains.tasks",
    # agent capability layer
    "agent",
    "agent.llm",
    "agent.llm.factory",
    "agent.llm.mock",
    "agent.llm.openai_compat",
    "agent.llm.routing",
    "agent.memory",
    "agent.permissions",
    "agent.planner",
    "agent.planner.extraction",
    "agent.planner.intent",
    "agent.planner.planner",
    "agent.tools",
    "agent.tools.assets",
    "agent.tools.education",
    "agent.tools.finance",
    "agent.tools.inventory",
    "agent.tools.projects",
    "agent.tools.registry",
    "agent.tools.serializers",
    "agent.tools.tasks",
    "agent.evaluator",
    # infrastructure
    "infrastructure",
    "infrastructure.automation",
    "infrastructure.automation.jobs",
    "infrastructure.automation.notifier",
    "infrastructure.automation.scheduler",
    "infrastructure.database",
    "infrastructure.memory",
    "infrastructure.memory.embeddings",
    "infrastructure.memory.factory",
    "infrastructure.memory.store",
    "infrastructure.telegram",
    "infrastructure.telegram.adapter",
    "infrastructure.telegram.client",
    "infrastructure.github",
    "infrastructure.notion",
    "infrastructure.calendar",
]


@pytest.mark.parametrize("module_name", PACKAGES)
def test_package_imports(module_name: str) -> None:
    """Every scaffolded package imports without error."""
    assert importlib.import_module(module_name) is not None
