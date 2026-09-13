"""Compact serializers for tool results (spec section 9, rule 12).

Tool outputs are fed back to the LLM, so they must be small and structured:
field names are short but unambiguous, values are JSON primitives, and nothing
the model does not need is included. This is one of the main token-cost levers
in Chiro -- never hand the model an ORM dump.
"""

from __future__ import annotations

from typing import Any

from domains.assets.models import Asset
from domains.inventory.models import InventoryItem
from domains.projects.models import Milestone, Project
from domains.tasks.models import Task


def project_dict(project: Project) -> dict[str, Any]:
    """Compact representation of a project."""
    return {
        "id": str(project.id),
        "name": project.name,
        "status": project.status.value,
        "priority": project.priority.value,
        "progress": project.progress,
        "due_date": project.due_date.isoformat() if project.due_date else None,
    }


def milestone_dict(milestone: Milestone) -> dict[str, Any]:
    """Compact representation of a milestone."""
    return {
        "id": str(milestone.id),
        "project_id": str(milestone.project_id),
        "name": milestone.name,
        "due_date": milestone.due_date.isoformat() if milestone.due_date else None,
        "completed": milestone.completed_at is not None,
    }


def task_dict(task: Task) -> dict[str, Any]:
    """Compact representation of a task."""
    return {
        "id": str(task.id),
        "title": task.title,
        "status": task.status.value,
        "priority": task.priority.value,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "estimated_minutes": task.estimated_minutes,
        "project_id": str(task.project_id) if task.project_id else None,
        "tags": list(task.tags or []),
    }


def asset_dict(asset: Asset) -> dict[str, Any]:
    """Compact representation of an asset (money as strings, never floats)."""
    return {
        "id": str(asset.id),
        "name": asset.name,
        "category": asset.category.value,
        "condition": asset.condition.value,
        "purchase_date": asset.purchase_date.isoformat() if asset.purchase_date else None,
        "purchase_price": str(asset.purchase_price) if asset.purchase_price is not None else None,
        "current_value": str(asset.current_value) if asset.current_value is not None else None,
        "warranty_until": (
            asset.warranty_until.isoformat() if asset.warranty_until else None
        ),
    }


def inventory_dict(item: InventoryItem) -> dict[str, Any]:
    """Compact representation of an inventory item."""
    return {
        "id": str(item.id),
        "name": item.name,
        "category": item.category,
        "quantity": item.quantity,
        "unit": item.unit,
        "min_quantity": item.min_quantity,
        "location": item.location,
        "low_stock": item.quantity <= item.min_quantity,
    }
